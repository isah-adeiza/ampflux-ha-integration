"""Runtime data container and typed ConfigEntry alias for AmpFlux."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry

if TYPE_CHECKING:
    from .actuator import AmpFluxActuator
    from .client import AmpFluxClient
    from .coordinator import AmpFluxCoordinator


@dataclass(slots=True)
class AmpFluxRuntimeData:
    """Objects stored on `entry.runtime_data` for an active AmpFlux entry."""

    client: AmpFluxClient
    coordinator: AmpFluxCoordinator
    actuator: AmpFluxActuator


type AmpFluxConfigEntry = ConfigEntry[AmpFluxRuntimeData]
