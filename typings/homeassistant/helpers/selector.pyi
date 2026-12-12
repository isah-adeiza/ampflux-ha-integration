from dataclasses import dataclass
from enum import StrEnum
from typing import Any

class NumberSelectorMode(StrEnum):
    BOX = "box"
    SLIDER = "slider"

class TextSelectorType(StrEnum):
    TEXT = "text"
    PASSWORD = "password"

@dataclass
class EntitySelectorConfig:
    domain: str | list[str] | None = None
    device_class: str | list[str] | None = None
    multiple: bool = False

class EntitySelector:
    def __init__(self, config: EntitySelectorConfig | None = None) -> None: ...
    def __call__(self, data: Any) -> Any: ...

@dataclass
class NumberSelectorConfig:
    min: float | None = None
    max: float | None = None
    step: float | str | None = None
    mode: NumberSelectorMode = NumberSelectorMode.BOX
    unit_of_measurement: str | None = None

class NumberSelector:
    def __init__(self, config: NumberSelectorConfig | None = None) -> None: ...
    def __call__(self, data: Any) -> Any: ...

@dataclass
class TextSelectorConfig:
    type: TextSelectorType = TextSelectorType.TEXT

class TextSelector:
    def __init__(self, config: TextSelectorConfig | None = None) -> None: ...
    def __call__(self, data: Any) -> Any: ...
