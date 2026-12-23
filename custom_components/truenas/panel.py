"""Sidebar panel for TrueNAS."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.loader import async_get_integration

from .const import DOMAIN

STATIC_URL = f"/api/{DOMAIN}/static"


async def async_register_static(hass: HomeAssistant) -> None:
    """Serve the panel's JavaScript."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                STATIC_URL, str(Path(__file__).parent / "frontend"), cache_headers=False
            )
        ]
    )


async def async_register_panel(hass: HomeAssistant, admin_only: bool) -> None:
    """Add the sidebar entry, replacing it if the admin setting changed."""
    if panel := hass.data.get(frontend.DATA_PANELS, {}).get(DOMAIN):
        if panel.require_admin == admin_only:
            return
        async_remove_panel(hass)

    # Version in the module URL so browsers fetch the new panel after an update
    version = (await async_get_integration(hass, DOMAIN)).version
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=DOMAIN,
        webcomponent_name="truenas-panel",
        sidebar_title="TrueNAS",
        sidebar_icon="mdi:nas",
        module_url=f"{STATIC_URL}/truenas-panel.js?v={version}",
        require_admin=admin_only,
    )


@callback
def async_remove_panel(hass: HomeAssistant) -> None:
    """Remove the sidebar entry."""
    frontend.async_remove_panel(hass, DOMAIN, warn_if_unknown=False)
