"""Config, Zeroconf, Reauth, Reconfigure, and Options flows for AmpFlux."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import uuid4

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .client import (
    AmpFluxAuthError,
    AmpFluxClient,
    AmpFluxConnectionError,
    AmpFluxProtocolError,
    AmpFluxRateLimitError,
)
from .const import (
    CONF_BEARER_TOKEN,
    CONF_CLIENT_ID,
    CONF_DEVICE_ID,
    CONF_DEVICE_NAME,
    CONF_FAILSAFE_TIMEOUT_S,
    CONF_FW_VERSION,
    CONF_HW_MODEL,
    CONF_MANAGED_ENTITIES,
    CONF_PAIRING_CODE,
    CONF_POWER_SENSORS,
    CONF_WS_PATH,
    DEFAULT_EDGE_PORT,
    DEFAULT_FAILSAFE_TIMEOUT_S,
    DEFAULT_WS_PATH,
    DOMAIN,
    MANAGED_DOMAINS,
)
from .protocol import PAIRING_CODE_RE, DeviceInfoResponse


def _build_entities_schema(
    *,
    managed_entities: list[str] | None = None,
    power_sensors: list[str] | None = None,
    failsafe_timeout_s: int = DEFAULT_FAILSAFE_TIMEOUT_S,
) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(
                CONF_MANAGED_ENTITIES,
                default=managed_entities if managed_entities is not None else [],
            ): EntitySelector(
                EntitySelectorConfig(domain=MANAGED_DOMAINS, multiple=True)
            ),
            vol.Optional(
                CONF_POWER_SENSORS,
                default=power_sensors if power_sensors is not None else [],
            ): EntitySelector(
                EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
            ),
            vol.Required(
                CONF_FAILSAFE_TIMEOUT_S,
                default=failsafe_timeout_s,
            ): NumberSelector(
                NumberSelectorConfig(
                    min=10,
                    max=600,
                    step=5,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="s",
                )
            ),
        }
    )


def _pairing_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_PAIRING_CODE): TextSelector(
                TextSelectorConfig(type=TextSelectorType.TEXT)
            )
        }
    )


class AmpFluxConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle config, discovery, reauth, and reconfigure flows for AmpFlux."""

    VERSION = 1

    def __init__(self) -> None:
        super().__init__()
        self._host: str | None = None
        self._port: int = DEFAULT_EDGE_PORT
        self._info: DeviceInfoResponse | None = None
        self._bearer_token: str | None = None
        self._ws_path: str = DEFAULT_WS_PATH
        self._client_id: str | None = None

    def _get_client_id(self) -> str:
        if self._client_id is None:
            self._client_id = f"ha-{uuid4().hex[:12]}"
        return self._client_id

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry[Any]) -> AmpFluxOptionsFlow:
        """Create the AmpFlux options flow handler."""
        del config_entry
        return AmpFluxOptionsFlow()

    async def _probe_device(self, host: str, port: int) -> DeviceInfoResponse:
        client = AmpFluxClient(async_get_clientsession(self.hass), host, port)
        return await client.async_get_info()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual host/port setup step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input[CONF_PORT])
            try:
                info = await self._probe_device(host, port)
            except AmpFluxConnectionError:
                errors["base"] = "cannot_connect"
            except AmpFluxProtocolError:
                errors["base"] = "unsupported_protocol"
            except Exception:
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(info.device_id)
                self._abort_if_unique_id_configured()
                self._host = host
                self._port = port
                self._info = info
                return await self.async_step_pair()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Required(CONF_PORT, default=DEFAULT_EDGE_PORT): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=65535)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle mDNS discovery of `_ampflux._tcp.local.`."""
        host = discovery_info.host
        port = discovery_info.port or DEFAULT_EDGE_PORT
        prop_device_id = discovery_info.properties.get("device_id")
        if isinstance(prop_device_id, str) and prop_device_id:
            await self.async_set_unique_id(prop_device_id)
            self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})

        try:
            info = await self._probe_device(host, port)
        except (AmpFluxConnectionError, AmpFluxProtocolError):
            return self.async_abort(reason="cannot_connect")

        await self.async_set_unique_id(info.device_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})

        self._host = host
        self._port = port
        self._info = info
        self.context["title_placeholders"] = {
            "name": info.device_name,
            "device_id": info.device_id,
        }
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm pairing with a Zeroconf-discovered Edge Box."""
        return await self._async_handle_pairing_step("zeroconf_confirm", user_input)

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Exchange 6-digit pairing code for a local bearer token."""
        return await self._async_handle_pairing_step("pair", user_input)

    async def _async_handle_pairing_step(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        assert self._host is not None
        assert self._info is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            code = str(user_input[CONF_PAIRING_CODE]).strip()
            if not PAIRING_CODE_RE.fullmatch(code):
                errors[CONF_PAIRING_CODE] = "invalid_pairing_code"
            else:
                client = AmpFluxClient(
                    async_get_clientsession(self.hass), self._host, self._port
                )
                try:
                    pair_resp = await client.async_pair_confirm(
                        pairing_code=code,
                        client_id=self._get_client_id(),
                    )
                except AmpFluxAuthError:
                    errors["base"] = "invalid_auth"
                except AmpFluxRateLimitError:
                    errors["base"] = "rate_limited"
                except AmpFluxConnectionError:
                    errors["base"] = "cannot_connect"
                except AmpFluxProtocolError:
                    errors["base"] = "unknown"
                else:
                    self._bearer_token = pair_resp.bearer_token
                    self._ws_path = pair_resp.ws_path
                    return await self.async_step_configure_entities()

        return self.async_show_form(
            step_id=step_id,
            data_schema=_pairing_schema(),
            errors=errors,
            description_placeholders={
                "device_name": self._info.device_name,
                "device_id": self._info.device_id,
                "host": self._host,
                "port": str(self._port),
            },
        )

    async def async_step_configure_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select initial allowlisted HA entities and failsafe release timeout."""
        assert self._host is not None
        assert self._info is not None
        assert self._bearer_token is not None

        if user_input is not None:
            managed = list(user_input.get(CONF_MANAGED_ENTITIES, []))
            power_sensors = list(user_input.get(CONF_POWER_SENSORS, []))
            failsafe_s = int(user_input.get(CONF_FAILSAFE_TIMEOUT_S, DEFAULT_FAILSAFE_TIMEOUT_S))
            return self.async_create_entry(
                title=f"{self._info.device_name} ({self._info.device_id})",
                data={
                    CONF_HOST: self._host,
                    CONF_PORT: self._port,
                    CONF_DEVICE_ID: self._info.device_id,
                    CONF_DEVICE_NAME: self._info.device_name,
                    CONF_HW_MODEL: self._info.hw_model,
                    CONF_FW_VERSION: self._info.fw_version,
                    CONF_BEARER_TOKEN: self._bearer_token,
                    CONF_CLIENT_ID: self._get_client_id(),
                    CONF_WS_PATH: self._ws_path,
                },
                options={
                    CONF_MANAGED_ENTITIES: managed,
                    CONF_POWER_SENSORS: power_sensors,
                    CONF_FAILSAFE_TIMEOUT_S: failsafe_s,
                },
            )

        return self.async_show_form(
            step_id="configure_entities",
            data_schema=_build_entities_schema(),
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication flow after WebSocket 4001 close."""
        del entry_data
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm new 6-digit pairing code to replace revoked bearer token."""
        reauth_entry = self._get_reauth_entry()
        host = str(reauth_entry.data[CONF_HOST])
        port = int(reauth_entry.data.get(CONF_PORT, DEFAULT_EDGE_PORT))
        device_name = str(reauth_entry.data.get(CONF_DEVICE_NAME, "AmpFlux Edge Box"))
        device_id = str(reauth_entry.data[CONF_DEVICE_ID])
        client_id = str(reauth_entry.data.get(CONF_CLIENT_ID, self._get_client_id()))
        errors: dict[str, str] = {}

        if user_input is not None:
            code = str(user_input[CONF_PAIRING_CODE]).strip()
            if not PAIRING_CODE_RE.fullmatch(code):
                errors[CONF_PAIRING_CODE] = "invalid_pairing_code"
            else:
                client = AmpFluxClient(async_get_clientsession(self.hass), host, port)
                try:
                    pair_resp = await client.async_pair_confirm(
                        pairing_code=code,
                        client_id=client_id,
                    )
                except AmpFluxAuthError:
                    errors["base"] = "invalid_auth"
                except AmpFluxRateLimitError:
                    errors["base"] = "rate_limited"
                except AmpFluxConnectionError:
                    errors["base"] = "cannot_connect"
                except AmpFluxProtocolError:
                    errors["base"] = "unknown"
                else:
                    return self.async_update_reload_and_abort(
                        reauth_entry,
                        data_updates={
                            CONF_BEARER_TOKEN: pair_resp.bearer_token,
                            CONF_WS_PATH: pair_resp.ws_path,
                            CONF_CLIENT_ID: client_id,
                        },
                        reason="reauth_successful",
                    )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_pairing_schema(),
            errors=errors,
            description_placeholders={
                "device_name": device_name,
                "device_id": device_id,
            },
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow updating LAN host and port for an existing Edge Box entry."""
        reconfigure_entry = self._get_reconfigure_entry()
        current_host = str(reconfigure_entry.data[CONF_HOST])
        current_port = int(reconfigure_entry.data.get(CONF_PORT, DEFAULT_EDGE_PORT))
        device_id = str(reconfigure_entry.data[CONF_DEVICE_ID])
        device_name = str(reconfigure_entry.data.get(CONF_DEVICE_NAME, "AmpFlux Edge Box"))
        errors: dict[str, str] = {}

        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input[CONF_PORT])
            try:
                info = await self._probe_device(host, port)
            except AmpFluxConnectionError:
                errors["base"] = "cannot_connect"
            except AmpFluxProtocolError:
                errors["base"] = "unsupported_protocol"
            except Exception:
                errors["base"] = "unknown"
            else:
                if info.device_id != device_id:
                    return self.async_abort(reason="device_mismatch")
                return self.async_update_reload_and_abort(
                    reconfigure_entry,
                    data_updates={
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_DEVICE_NAME: info.device_name,
                        CONF_HW_MODEL: info.hw_model,
                        CONF_FW_VERSION: info.fw_version,
                    },
                    reason="reconfigure_successful",
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=current_host): str,
                    vol.Required(CONF_PORT, default=current_port): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=65535)
                    ),
                }
            ),
            errors=errors,
            description_placeholders={
                "device_name": device_name,
                "device_id": device_id,
            },
        )


class AmpFluxOptionsFlow(OptionsFlow):
    """Manage allowlisted entities and failsafe timeout after initial setup."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit allowlist and failsafe options."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_MANAGED_ENTITIES: list(user_input.get(CONF_MANAGED_ENTITIES, [])),
                    CONF_POWER_SENSORS: list(user_input.get(CONF_POWER_SENSORS, [])),
                    CONF_FAILSAFE_TIMEOUT_S: int(
                        user_input.get(CONF_FAILSAFE_TIMEOUT_S, DEFAULT_FAILSAFE_TIMEOUT_S)
                    ),
                }
            )

        current_managed = list(self.config_entry.options.get(CONF_MANAGED_ENTITIES, []))
        current_sensors = list(self.config_entry.options.get(CONF_POWER_SENSORS, []))
        current_failsafe = int(
            self.config_entry.options.get(CONF_FAILSAFE_TIMEOUT_S, DEFAULT_FAILSAFE_TIMEOUT_S)
        )
        return self.async_show_form(
            step_id="init",
            data_schema=_build_entities_schema(
                managed_entities=current_managed,
                power_sensors=current_sensors,
                failsafe_timeout_s=current_failsafe,
            ),
        )
