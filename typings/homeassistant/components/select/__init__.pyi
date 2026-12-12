from ...helpers.entity import Entity

class SelectEntity(Entity):
    _attr_options: list[str]
    _attr_current_option: str | None
    @property
    def current_option(self) -> str | None: ...
    async def async_select_option(self, option: str) -> None: ...
