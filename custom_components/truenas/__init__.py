"""The TrueNAS integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .cleanup import OrphanTracker, async_delete_issue
from .const import (
    CONF_ADMIN_ONLY,
    CONF_PANEL,
    DOMAIN,
    PANEL_MODES,
    PLATFORMS,
    SIGNAL_UPDATED,
)
from .coordinator import TrueNASCoordinator
from .datasets import async_apply_selection
from .hooks import async_register_webhook
from .notifier import ProblemNotifier
from .panel import async_register_panel, async_register_static, async_remove_panel
from .panel_api import async_register_websocket
from .problem_repairs import ProblemRepairs, async_delete_problem_issues

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


# ---------------------------
#   async_setup
# ---------------------------
async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register what only needs registering once."""
    hass.data.setdefault(DOMAIN, {})
    await async_register_static(hass)
    async_register_websocket(hass)
    return True


# ---------------------------
#   async_setup_entry
# ---------------------------
async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Set up TrueNAS config entry."""
    coordinator = TrueNASCoordinator(hass, config_entry)
    await coordinator.async_config_entry_first_refresh()
    coordinator.orphans = OrphanTracker(hass, coordinator)
    coordinator.repairs = ProblemRepairs(hass, coordinator)
    hass.data.setdefault(DOMAIN, {})[config_entry.entry_id] = coordinator
    async_apply_selection(hass, coordinator)
    await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)

    notifier = ProblemNotifier(hass, coordinator)
    await notifier.async_load()
    config_entry.async_on_unload(notifier.async_stop)

    @callback
    def _refreshed() -> None:
        coordinator.orphans.async_check()
        notifier.async_check()
        coordinator.repairs.async_check()
        async_dispatcher_send(hass, SIGNAL_UPDATED)

    config_entry.async_on_unload(coordinator.async_add_listener(_refreshed))
    async_register_webhook(hass, config_entry)
    entries = [config_entry, *hass.config_entries.async_loaded_entries(DOMAIN)]
    admin_only = any(entry.options.get(CONF_ADMIN_ONLY, True) for entry in entries)
    mode = max(
        (entry.options.get(CONF_PANEL, "sidebar") for entry in entries),
        key=PANEL_MODES.index,
    )
    await async_register_panel(hass, admin_only, mode)
    async_dispatcher_send(hass, SIGNAL_UPDATED)
    notifier.async_check()
    coordinator.repairs.async_check()
    return True


# ---------------------------
#   async_unload_entry
# ---------------------------
async def async_unload_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Unload TrueNAS config entry."""

    if unload_ok := await hass.config_entries.async_unload_platforms(
        config_entry, PLATFORMS
    ):
        hass.data[DOMAIN].pop(config_entry.entry_id)
        async_dispatcher_send(hass, SIGNAL_UPDATED)

    return unload_ok


# ---------------------------
#   async_remove_entry
# ---------------------------
async def async_remove_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> None:
    """Clean up the panel and repairs when the integration is removed."""
    async_delete_issue(hass, config_entry.entry_id)
    async_delete_problem_issues(hass, config_entry.entry_id)
    if not hass.data.get(DOMAIN):
        async_remove_panel(hass)
