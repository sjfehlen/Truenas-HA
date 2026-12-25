"""Config flow to configure TrueNAS."""

from __future__ import annotations

from collections.abc import Mapping
from logging import getLogger
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import (
    CONF_API_KEY,
    CONF_HOST,
    CONF_NAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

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
    DEFAULT_DEVICE_NAME,
    DEFAULT_HOST,
    DEFAULT_SSL_VERIFY,
    DOMAIN,
    NOTIFY_TYPES,
    PANEL_MODES,
)
from .settings import current
from .api import TrueNASAPI

_LOGGER = getLogger(__name__)


def _base_schema(truenas_config: Mapping[str, Any]) -> vol.Schema:
    """Generate base schema."""
    base_schema = {
        vol.Required(
            CONF_NAME, default=truenas_config.get(CONF_NAME) or DEFAULT_DEVICE_NAME
        ): str,
        vol.Required(
            CONF_HOST, default=truenas_config.get(CONF_HOST) or DEFAULT_HOST
        ): str,
        vol.Required(CONF_API_KEY, default=truenas_config.get(CONF_API_KEY) or ""): str,
        vol.Required(
            CONF_VERIFY_SSL,
            default=truenas_config.get(CONF_VERIFY_SSL) or DEFAULT_SSL_VERIFY,
        ): bool,
    }

    return vol.Schema(base_schema)


def _reconfigure_schema(truenas_config: Mapping[str, Any]) -> vol.Schema:
    """Generate base schema."""
    base_schema = {
        vol.Required(
            CONF_HOST, default=truenas_config.get(CONF_HOST) or DEFAULT_HOST
        ): str,
        vol.Required(CONF_API_KEY, default=truenas_config.get(CONF_API_KEY) or ""): str,
        vol.Required(
            CONF_VERIFY_SSL,
            default=truenas_config.get(CONF_VERIFY_SSL) or DEFAULT_SSL_VERIFY,
        ): bool,
    }

    return vol.Schema(base_schema)


# ---------------------------
#   configured_instances
# ---------------------------
@callback
def configured_instances(hass):
    """Return a set of configured instances."""
    return {
        entry.data[CONF_NAME] for entry in hass.config_entries.async_entries(DOMAIN)
    }


# ---------------------------
#   TrueNASConfigFlow
# ---------------------------
class TrueNASConfigFlow(ConfigFlow, domain=DOMAIN):
    """TrueNASConfigFlow class."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self.truenas_config: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> TrueNASOptionsFlow:
        """Return the options flow."""
        return TrueNASOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a flow initialized by the user."""
        truenas_config = self.truenas_config
        errors = {}

        if user_input is not None:
            truenas_config.update(user_input)

            # Check if instance with this name already exists
            if truenas_config[CONF_NAME] in configured_instances(self.hass):
                errors["base"] = "name_exists"

            # Test connection
            api = await self.hass.async_add_executor_job(
                TrueNASAPI,
                truenas_config[CONF_HOST],
                truenas_config[CONF_API_KEY],
                truenas_config[CONF_VERIFY_SSL],
            )

            conn, errorcode = await self.hass.async_add_executor_job(
                api.connection_test
            )

            if not conn:
                errors[CONF_HOST] = errorcode
                _LOGGER.error("TrueNAS connection error (%s)", errorcode)

            # Save instance
            if not errors:
                return self.async_create_entry(
                    title=truenas_config[CONF_NAME], data=truenas_config
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_base_schema(truenas_config),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        truenas_config = self.truenas_config
        reconfigure_entry = self._get_reconfigure_entry()
        errors = {}

        if user_input is not None:
            truenas_config.update(user_input)

            # Test connection
            api = await self.hass.async_add_executor_job(
                TrueNASAPI,
                truenas_config[CONF_HOST],
                truenas_config[CONF_API_KEY],
                truenas_config[CONF_VERIFY_SSL],
            )

            conn, errorcode = await self.hass.async_add_executor_job(
                api.connection_test
            )

            if not conn:
                errors[CONF_HOST] = errorcode
                _LOGGER.error("TrueNAS connection error (%s)", errorcode)

            # Save instance
            if not errors:
                return self.async_update_reload_and_abort(
                    self._get_reconfigure_entry(),
                    title=reconfigure_entry.data[CONF_NAME],
                    data_updates=truenas_config,
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_reconfigure_schema(reconfigure_entry.data),
            errors=errors,
        )


class TrueNASOptionsFlow(OptionsFlowWithReload):
    """Panel and monitoring settings."""

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        """Show and save the settings."""
        options = self.config_entry.options
        errors: dict[str, str] = {}
        if user_input is not None:
            values = current(options)
            if user_input.get(CONF_POOL_CRITICAL, values[CONF_POOL_CRITICAL]) < (
                user_input.get(CONF_POOL_WARN, values[CONF_POOL_WARN])
            ):
                errors["base"] = "critical_below_warning"
            else:
                # An emptied list is left out of the input, so drop its old value
                lists = {CONF_DATASETS, CONF_IGNORED_SERVICES, CONF_IGNORED_APPS,
                         CONF_NOTIFY, CONF_SCRUTINY_URL}
                kept = {k: v for k, v in options.items() if k not in lists}
                if CONF_NOTIFY_TYPES in kept:
                    kept[CONF_NOTIFY_TYPES] = list(kept[CONF_NOTIFY_TYPES])
                return self.async_create_entry(data={**kept, **user_input})
            options = {**options, **user_input}

        selected = options.get(CONF_DATASETS, [])
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        # Keep picked datasets listed even while TrueNAS does not report them
        datasets = set(selected)
        if coordinator:
            datasets.update(item["id"] for item in coordinator.ds["dataset"].values())

        ignored = options.get(CONF_IGNORED_SERVICES, [])
        services = set(ignored)
        if coordinator:
            services.update(
                item["service"] for item in coordinator.ds["service"].values()
            )

        ignored_apps = options.get(CONF_IGNORED_APPS, [])
        apps = set(ignored_apps)
        if coordinator:
            apps.update(str(item["id"]) for item in coordinator.ds["app"].values())

        values = current(options)

        def number(key: str, low: int, high: int) -> dict:
            return {
                vol.Required(key, default=values[key]): vol.All(
                    vol.Coerce(int), vol.Range(min=low, max=high)
                )
            }

        notify = options.get(CONF_NOTIFY, [])
        targets = set(notify) | {
            name
            for name in self.hass.services.async_services_for_domain("notify")
            if name.startswith("mobile_app_")
        }

        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=vol.Schema(
                {
                    # suggested_value, not default, so the list can be emptied
                    vol.Optional(
                        CONF_DATASETS, description={"suggested_value": selected}
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=sorted(datasets),
                            multiple=True,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(
                        CONF_DATASET_CHILDREN,
                        default=options.get(CONF_DATASET_CHILDREN, True),
                    ): bool,
                    vol.Optional(
                        CONF_IGNORED_SERVICES,
                        description={"suggested_value": ignored},
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=sorted(services),
                            multiple=True,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Optional(
                        CONF_IGNORED_APPS,
                        description={"suggested_value": ignored_apps},
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=sorted(apps),
                            multiple=True,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Optional(
                        CONF_NOTIFY, description={"suggested_value": notify}
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=sorted(targets),
                            multiple=True,
                            custom_value=True,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(
                        CONF_NOTIFY_TYPES, default=values[CONF_NOTIFY_TYPES]
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=list(NOTIFY_TYPES),
                            multiple=True,
                            translation_key=CONF_NOTIFY_TYPES,
                        )
                    ),
                    **number(CONF_POOL_WARN, 1, 100),
                    **number(CONF_POOL_CRITICAL, 1, 100),
                    **number(CONF_DISK_TEMP, 0, 100),
                    **number(CONF_REFRESH, 30, 600),
                    vol.Optional(
                        CONF_SCRUTINY_URL,
                        description={
                            "suggested_value": options.get(CONF_SCRUTINY_URL, "")
                        },
                    ): str,
                    vol.Required(CONF_PANEL, default=values[CONF_PANEL]): SelectSelector(
                        SelectSelectorConfig(
                            options=list(PANEL_MODES),
                            translation_key=CONF_PANEL,
                            mode=SelectSelectorMode.LIST,
                        )
                    ),
                    vol.Required(
                        CONF_ADMIN_ONLY, default=options.get(CONF_ADMIN_ONLY, True)
                    ): bool,
                }
            ),
        )
