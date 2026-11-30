# SPDX-License-Identifier: Apache-2.0
"""The external entities the test entries are configured with.

The shared fixtures in ``conftest.py`` set these on every entry, so the suite
runs against a room that has a weather entity and a Sun on window entity. Tests
of a room without them build their own entry.
"""

from __future__ import annotations

from custom_components.climate_adapt.const import (
    CONF_SUN_ON_WINDOW,
    CONF_WEATHER_ENTITY,
)

SUN_ENTITY = "sun.sun"
WEATHER_ENTITY = "weather.home"
SUN_ON_WINDOW = "binary_sensor.office_sun_on_window"

EXTERNAL_ENTITIES = {
    CONF_WEATHER_ENTITY: WEATHER_ENTITY,
    CONF_SUN_ON_WINDOW: SUN_ON_WINDOW,
}
