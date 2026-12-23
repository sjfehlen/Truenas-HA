"""What is wrong right now, and what can be updated."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_DISK_TEMP,
    CONF_IGNORED_SERVICES,
    CONF_POOL_WARN,
    DEFAULTS,
    DOMAIN,
    INFO_ALERT_LEVELS,
)

TASKS = {
    "cloudsync": ("Cloud sync", "description"),
    "cronjob": ("Cron job", "name"),
    "rsynctask": ("Rsync", "name"),
    "replication": ("Replication", "name"),
    "snapshottask": ("Snapshot task", "dataset"),
}


def find_problems(coordinator) -> dict[str, str]:
    """Return {key: message} for everything that needs attention."""
    ds = coordinator.ds
    ignored = coordinator.config_entry.options.get(CONF_IGNORED_SERVICES, [])
    problems = {}
    options = coordinator.config_entry.options
    full = options.get(CONF_POOL_WARN, DEFAULTS[CONF_POOL_WARN])
    hot = options.get(CONF_DISK_TEMP, DEFAULTS[CONF_DISK_TEMP])

    for pool in list(ds["pool"].values()):
        if not pool.get("healthy", True):
            problems[f"pool:{pool['name']}"] = (
                f"Pool {pool['name']} is {pool.get('status', 'unhealthy')}"
            )
        if (pool.get("usage") or 0) >= full:
            problems[f"pool_usage:{pool['name']}"] = (
                f"Pool {pool['name']} is over {full} % full"
            )

    for kind, (label, field) in TASKS.items():
        for task in list(ds[kind].values()):
            if task.get("state") in ("FAILED", "ERROR"):
                name = task.get(field) or task.get("name") or task["id"]
                problems[f"{kind}:{task['id']}"] = f"{label} failed: {name}"

    for app in list(ds["app"].values()):
        if app["state"] == "CRASHED":
            problems[f"app:{app['id']}"] = f"App {app['name']} crashed"

    for service in list(ds["service"].values()):
        name = service["service"]
        if service.get("enable") and not service.get("running") and name not in ignored:
            problems[f"service:{name}"] = f"Service {name} is stopped"

    for disk in list(ds["disk"].values()):
        health = disk.get("health") or {}
        if reasons := health.get("reasons"):
            problems[f"disk:{disk['name']}"] = (
                f"Disk {disk['name']}: {', '.join(reasons)}"
            )

    for disk in list(ds["disk"].values()):
        if hot and (disk.get("temperature") or 0) >= hot:
            problems[f"disk_temp:{disk['name']}"] = f"Disk {disk['name']} is running hot"

    for alert in list(ds["alert"].values()):
        if alert["level"] not in INFO_ALERT_LEVELS:
            problems[f"alert:{alert['id']}"] = alert["message"]

    return problems


def system_update_skipped(hass: HomeAssistant, coordinator) -> bool:
    """Return True if the pending TrueNAS version was skipped in Home Assistant."""
    system = coordinator.ds["system_info"]
    if not system.get("update_available"):
        return False

    inst = coordinator.config_entry.data["name"]
    entity_id = er.async_get(hass).async_get_entity_id(
        "update", DOMAIN, f"{inst.lower()}-system_update"
    )
    state = hass.states.get(entity_id) if entity_id else None
    return bool(
        state
        and state.attributes.get("skipped_version") == system.get("update_version")
    )


def pending_updates(hass: HomeAssistant, coordinator) -> list[str]:
    """Return the names of everything with an update."""
    system = coordinator.ds["system_info"]
    names = []
    if system.get("update_available") and not system_update_skipped(hass, coordinator):
        names.append(f"TrueNAS {system.get('update_version')}")

    names.extend(
        sorted(
            app["name"]
            for app in list(coordinator.ds["app"].values())
            if app.get("update_available") or app.get("image_updates_available")
        )
    )
    return names
