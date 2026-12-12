import aiohttp

from ..core import HomeAssistant

def async_get_clientsession(
    hass: HomeAssistant, verify_ssl: bool = True
) -> aiohttp.ClientSession: ...
