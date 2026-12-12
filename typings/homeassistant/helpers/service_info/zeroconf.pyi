from dataclasses import dataclass

@dataclass
class ZeroconfServiceInfo:
    host: str
    port: int | None
    hostname: str
    type: str
    name: str
    properties: dict[str, str]
