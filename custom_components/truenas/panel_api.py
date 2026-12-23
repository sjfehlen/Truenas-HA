"""Websocket API that feeds the TrueNAS panel."""

from __future__ import annotations

from datetime import datetime
from time import monotonic
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend, websocket_api
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import lookups, settings
from .actions import rollback_versions, run_action, upgrade_summary
from .cleanup import PLATFORM_TYPES
from .const import (
    CONF_DISK_TEMP,
    CONF_IGNORED_APPS,
    CONF_IGNORED_SERVICES,
    CONF_POOL_CRITICAL,
    CONF_POOL_WARN,
    CONF_SCRUTINY_URL,
    DOMAIN,
    SIGNAL_UPDATED,
)
from .datasets import is_monitored
from .entity import build_unique_id
from .hooks import async_webhook_url
from .problems import system_update_skipped

# data path -> {field in the payload: (platform, description key)}
ITEM_ENTITIES = {
    "pool": {"free_entity": ("sensor", "pool_free")},
    "dataset": {"used_entity": ("sensor", "dataset")},
    "disk": {"temperature_entity": ("sensor", "disk")},
    "interface": {
        "rx_entity": ("sensor", "traffic_rx"),
        "tx_entity": ("sensor", "traffic_tx"),
    },
}
SYSTEM_ENTITIES = {
    "cpu": "system_cpu_usage",
    "memory": "system_memory_usage",
    "temperature": "system_cpu_temperature",
    "load": "system_load_shortterm",
    "arc": "system_cache_size-arc_value",
}


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in list(value.items())}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


@callback
def _check_access(hass: HomeAssistant, connection) -> None:
    """Follow the panel's admin-only setting."""
    panel = hass.data.get(frontend.DATA_PANELS, {}).get(DOMAIN)
    if not connection.user.is_admin and (panel is None or panel.require_admin):
        raise Unauthorized


def build_instance(
    hass: HomeAssistant, coordinator, is_admin: bool = False
) -> dict[str, Any]:
    """Everything the panel shows for one TrueNAS."""
    inst = coordinator.config_entry.data[CONF_NAME]
    registry = er.async_get(hass)
    descriptions = {
        (domain, description.key): description
        for domain, types in PLATFORM_TYPES.items()
        for description in types
    }

    def entity_id(domain: str, key: str, item=None) -> str | None:
        unique_id = build_unique_id(inst, descriptions[(domain, key)], item)
        return registry.async_get_entity_id(domain, DOMAIN, unique_id)

    payload: dict[str, Any] = {
        "entry_id": coordinator.config_entry.entry_id,
        "name": inst,
        "connected": coordinator.last_update_success,
        "system": _json_safe(coordinator.ds["system_info"]),
        "entities": {
            name: entity_id("sensor", key) for name, key in SYSTEM_ENTITIES.items()
        },
        "orphans": len(coordinator.orphans.confirmed),
        "scrutiny": {
            "url": coordinator.config_entry.options.get(CONF_SCRUTINY_URL, ""),
            "reachable": coordinator.scrutiny.reachable,
        }
        if coordinator.scrutiny
        else None,
        "ups": coordinator.ups,
        "limits": {
            key: settings.current(coordinator.config_entry.options)[key]
            for key in (
                CONF_POOL_WARN,
                CONF_POOL_CRITICAL,
                CONF_DISK_TEMP,
                CONF_IGNORED_APPS,
            )
        },
        # The webhook address is a secret
        "webhook_url": async_webhook_url(hass, coordinator.config_entry)
        if is_admin
        else "",
    }
    payload["system"].pop("system_serial", None)

    # A version skipped in Home Assistant is not counted as a pending update
    payload["system"]["update_skipped"] = system_update_skipped(hass, coordinator)

    for path, data in list(coordinator.ds.items()):
        if path == "system_info":
            continue
        items = []
        for uid, values in list(data.items()):
            if path == "dataset" and not is_monitored(
                coordinator.config_entry.options, values["id"]
            ):
                continue
            item = _json_safe(values)
            item["uid"] = str(uid)
            if path == "service":
                item["ignored"] = values["service"] in (
                    coordinator.config_entry.options.get(CONF_IGNORED_SERVICES, [])
                )
            item.pop("serial", None)
            # App notes can include first-login details
            if path == "app" and not is_admin and "details" in item:
                item["details"]["notes"] = ""
            for field, (domain, key) in ITEM_ENTITIES.get(path, {}).items():
                item[field] = entity_id(domain, key, values)
            items.append(item)
        payload[path] = items

    return payload


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(hass, connection, msg) -> None:
    """Send a snapshot now and after every refresh."""
    _check_access(hass, connection)

    @callback
    def forward() -> None:
        # Stop sending if the setting was tightened while the panel was open
        try:
            _check_access(hass, connection)
        except Unauthorized:
            return

        connection.send_message(
            websocket_api.event_message(
                msg["id"],
                {
                    "instances": [
                        build_instance(hass, coordinator, connection.user.is_admin)
                        for coordinator in hass.data.get(DOMAIN, {}).values()
                    ]
                },
            )
        )

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(
        hass, SIGNAL_UPDATED, forward
    )
    connection.send_result(msg["id"])
    forward()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/action",
        vol.Required("entry_id"): str,
        vol.Required("kind"): str,
        vol.Required("action"): str,
        vol.Optional("uid"): str,
        vol.Optional("version"): str,
    }
)
@websocket_api.async_response
async def ws_action(hass, connection, msg) -> None:
    """Run an action, then refresh."""
    _check_access(hass, connection)
    # Powering off the NAS stays with admins whatever the setting
    if msg["kind"] == "system" and not connection.user.is_admin:
        raise Unauthorized

    coordinator = hass.data.get(DOMAIN, {}).get(msg["entry_id"])
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "TrueNAS is not loaded")
        return

    try:
        await hass.async_add_executor_job(
            run_action,
            coordinator,
            msg["kind"],
            msg["action"],
            msg.get("uid"),
            msg.get("version"),
        )
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "action_failed", str(err))
        return

    connection.send_result(msg["id"])
    await coordinator.async_request_refresh()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/rollback_versions",
        vol.Required("entry_id"): str,
        vol.Required("uid"): str,
    }
)
@websocket_api.async_response
async def ws_rollback_versions(hass, connection, msg) -> None:
    """List the versions an app can go back to."""
    _check_access(hass, connection)
    coordinator = hass.data.get(DOMAIN, {}).get(msg["entry_id"])
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "TrueNAS is not loaded")
        return

    try:
        versions = await hass.async_add_executor_job(
            rollback_versions, coordinator, msg["uid"]
        )
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "action_failed", str(err))
        return

    connection.send_result(msg["id"], {"versions": versions})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/upgrade_summary",
        vol.Required("entry_id"): str,
        vol.Required("uid"): str,
    }
)
@websocket_api.async_response
async def ws_upgrade_summary(hass, connection, msg) -> None:
    """Describe an app's pending update."""
    _check_access(hass, connection)
    coordinator = hass.data.get(DOMAIN, {}).get(msg["entry_id"])
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "TrueNAS is not loaded")
        return

    try:
        summary = await hass.async_add_executor_job(
            upgrade_summary, coordinator, msg["uid"]
        )
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "action_failed", str(err))
        return

    connection.send_result(msg["id"], summary)


def _command(name: str, fields: dict, handler, admin: bool = False) -> tuple:
    """A websocket command about one TrueNAS; handler returns the reply."""

    @websocket_api.async_response
    async def run(hass, connection, msg) -> None:
        _check_access(hass, connection)
        if admin and not connection.user.is_admin:
            raise Unauthorized

        coordinator = hass.data.get(DOMAIN, {}).get(msg["entry_id"])
        if coordinator is None:
            connection.send_error(msg["id"], "not_found", "TrueNAS is not loaded")
            return

        try:
            result = await handler(hass, coordinator, msg)
        except vol.Invalid as err:
            connection.send_error(msg["id"], "invalid", err.msg)
        except (HomeAssistantError, OSError, RuntimeError) as err:
            connection.send_error(msg["id"], "action_failed", str(err))
        else:
            connection.send_result(msg["id"], result)

    command = f"{DOMAIN}/{name}"
    schema = websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend(
        {vol.Required("type"): command, vol.Required("entry_id"): str, **fields}
    )
    return command, run, schema


def _blocking(function, *names):
    async def handler(hass, coordinator, msg):
        return await hass.async_add_executor_job(
            function, coordinator, *(msg[n] for n in names)
        )

    return handler


async def _get_settings(hass, coordinator, msg):
    return settings.read(hass, coordinator)


async def _set_settings(hass, coordinator, msg):
    settings.save(hass, coordinator, msg["settings"])


async def _app_stats(hass, coordinator, msg):
    # Asking TrueNAS takes seconds, so panels share the answer
    async with coordinator.stats_lock:
        taken, stats = coordinator.stats
        if monotonic() - taken > 5:
            stats = await hass.async_add_executor_job(lookups.app_stats, coordinator)
            coordinator.stats = (monotonic(), stats)
    return stats


async def _delete_snapshot(hass, coordinator, msg):
    await hass.async_add_executor_job(
        lookups.delete_snapshot, coordinator, msg["uid"], msg["snapshot"]
    )


UID = {vol.Required("uid"): str}

COMMANDS = (
    _command("settings", {}, _get_settings, admin=True),
    _command("save_settings", {vol.Required("settings"): dict}, _set_settings, admin=True),
    # Errors, logs and deleting stay with admins: they can expose or lose data
    _command(
        "task_error",
        {vol.Required("kind"): str, **UID},
        _blocking(lookups.task_error, "kind", "uid"),
        admin=True,
    ),
    _command(
        "app_logs",
        {vol.Required("container_id"): str, **UID},
        _blocking(lookups.app_logs, "uid", "container_id"),
        admin=True,
    ),
    _command("app_stats", {}, _app_stats),
    _command("snapshots", UID, _blocking(lookups.snapshots, "uid")),
    _command(
        "delete_snapshot",
        {vol.Required("snapshot"): str, **UID},
        _delete_snapshot,
        admin=True,
    ),
)


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    """Register the panel's websocket commands."""
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_action)
    websocket_api.async_register_command(hass, ws_rollback_versions)
    websocket_api.async_register_command(hass, ws_upgrade_summary)
    for command in COMMANDS:
        websocket_api.async_register_command(hass, *command)
