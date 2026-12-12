"""Constants for the AmpFlux Home Assistant integration."""

from __future__ import annotations

DOMAIN = "ampflux"
PROTOCOL_VERSION = 1

MDNS_SERVICE_TYPE = "_ampflux._tcp.local."
DEFAULT_EDGE_PORT = 8088
DEFAULT_WS_PATH = "/ws/ha"

WS_CLOSE_AUTH_FAILED = 4001

HEARTBEAT_INTERVAL_S = 10
HEARTBEAT_TIMEOUT_S = 30
DEFAULT_FAILSAFE_TIMEOUT_S = 60

PAIRING_CODE_LENGTH = 6
PAIRING_CODE_TTL_S = 300

CONF_DEVICE_ID = "device_id"
CONF_DEVICE_NAME = "device_name"
CONF_HW_MODEL = "hw_model"
CONF_FW_VERSION = "fw_version"
CONF_BEARER_TOKEN = "bearer_token"
CONF_CLIENT_ID = "client_id"
CONF_WS_PATH = "ws_path"
CONF_PAIRING_CODE = "pairing_code"
CONF_MANAGED_ENTITIES = "managed_entities"
CONF_POWER_SENSORS = "power_sensors"
CONF_POWER_SENSOR_MAP = "power_sensor_map"
CONF_FAILSAFE_TIMEOUT_S = "failsafe_timeout_s"

MANAGED_DOMAINS: list[str] = ["switch", "climate", "number", "select", "input_boolean"]

RECONNECT_INITIAL_S = 2.0
RECONNECT_MAX_S = 30.0
CONTEXT_TTL_S = 15.0
CONTEXT_MAX_SIZE = 256

OPERATING_MODES: list[str] = ["auto", "grid_backup", "solar_priority", "manual"]
