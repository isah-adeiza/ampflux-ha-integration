from collections.abc import Iterable
from typing import Protocol

from .entity import Entity

class AddEntitiesCallback(Protocol):
    def __call__(
        self, new_entities: Iterable[Entity], update_before_add: bool = False
    ) -> None: ...
