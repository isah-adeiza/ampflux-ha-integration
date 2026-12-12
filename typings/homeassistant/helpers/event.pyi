from collections.abc import Callable, Coroutine, Iterable
from typing import Any

from ..core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant

def async_track_state_change_event(
    hass: HomeAssistant,
    entity_ids: str | Iterable[str],
    action: Callable[[Event[EventStateChangedData]], Coroutine[Any, Any, None] | None],
) -> CALLBACK_TYPE: ...
