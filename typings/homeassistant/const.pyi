from enum import StrEnum

CONF_HOST: str
CONF_PORT: str
PERCENTAGE: str
STATE_UNAVAILABLE: str
STATE_UNKNOWN: str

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
