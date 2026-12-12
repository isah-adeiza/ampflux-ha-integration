"""Pytest setup installing the in-process Home Assistant harness."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from ha_harness import FakeHomeAssistant, install_ha_harness

install_ha_harness()


@pytest.fixture
async def hass() -> AsyncIterator[FakeHomeAssistant]:
    """Provide an isolated FakeHomeAssistant instance for each test."""
    instance = FakeHomeAssistant()
    try:
        yield instance
    finally:
        await instance.async_close()
