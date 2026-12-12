from collections.abc import Iterable, Mapping
from typing import Any

def async_redact_data(data: Mapping[str, Any], to_redact: Iterable[str]) -> dict[str, Any]: ...
