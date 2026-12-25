"""The settings the panel can edit."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_ADMIN_ONLY,
    CONF_DATASET_CHILDREN,
    CONF_DATASETS,
    CONF_DISK_TEMP,
    CONF_IGNORED_APPS,
    CONF_IGNORED_SERVICES,
    CONF_NOTIFY,
    CONF_NOTIFY_TYPES,
    CONF_PANEL,
    CONF_POOL_CRITICAL,
    CONF_POOL_WARN,
    CONF_REFRESH,
    CONF_SCRUTINY_URL,
    DEFAULTS,
    NOTIFY_TYPES,
    PANEL_MODES,
)


def _url(value: str) -> str:
    value = value.strip()
    if value and not value.startswith(("http://", "https://")):
        raise vol.Invalid("The address has to start with http:// or https://")
    return value


def _ordered(settings: dict) -> dict:
    if settings[CONF_POOL_CRITICAL] < settings[CONF_POOL_WARN]:
        raise vol.Invalid("The critical level can't be below the warning level")
    return settings


def _number(low: int, high: int):
    return vol.All(vol.Coerce(int), vol.Range(min=low, max=high))


SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Required(CONF_DATASETS): [str],
            vol.Required(CONF_DATASET_CHILDREN): bool,
            vol.Required(CONF_IGNORED_SERVICES): [str],
            vol.Required(CONF_IGNORED_APPS): [str],
            vol.Required(CONF_NOTIFY): [cv.slug],
            vol.Required(CONF_NOTIFY_TYPES): [vol.In(NOTIFY_TYPES)],
            vol.Required(CONF_SCRUTINY_URL): vol.All(str, _url),
            vol.Required(CONF_ADMIN_ONLY): bool,
            vol.Required(CONF_PANEL): vol.In(PANEL_MODES),
            vol.Required(CONF_POOL_WARN): _number(1, 100),
            vol.Required(CONF_POOL_CRITICAL): _number(1, 100),
            vol.Required(CONF_DISK_TEMP): _number(0, 100),
            vol.Required(CONF_REFRESH): _number(30, 600),
        }
    ),
    _ordered,
)


def current(options) -> dict:
    """Every setting with its default filled in."""
    return {key: options.get(key, default) for key, default in DEFAULTS.items()}


def read(hass: HomeAssistant, coordinator) -> dict:
    """The settings and what can be picked for each."""
    values = current(coordinator.config_entry.options)
    ds = coordinator.ds

    def choices(key: str, found) -> list[str]:
        # Keep picked items listed even while TrueNAS does not report them
        return sorted(set(values[key]) | set(found))

    return {
        "values": values,
        "choices": {
            CONF_DATASETS: choices(
                CONF_DATASETS, (d["id"] for d in ds["dataset"].values())
            ),
            CONF_IGNORED_SERVICES: choices(
                CONF_IGNORED_SERVICES, (s["service"] for s in ds["service"].values())
            ),
            CONF_IGNORED_APPS: choices(
                CONF_IGNORED_APPS, (str(a["id"]) for a in ds["app"].values())
            ),
            CONF_NOTIFY: choices(
                CONF_NOTIFY,
                (
                    name
                    for name in hass.services.async_services_for_domain("notify")
                    if name.startswith("mobile_app_")
                ),
            ),
            CONF_NOTIFY_TYPES: list(NOTIFY_TYPES),
        },
    }


def save(hass: HomeAssistant, coordinator, settings: dict) -> None:
    """Store checked settings and reload so they take effect."""
    entry = coordinator.config_entry
    options = {**entry.options, **SCHEMA(settings)}
    if options != dict(entry.options):
        hass.config_entries.async_update_entry(entry, options=options)
        hass.config_entries.async_schedule_reload(entry.entry_id)
