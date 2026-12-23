"""Actions the panel can run on TrueNAS."""

from __future__ import annotations

import time

from datetime import datetime

from homeassistant.exceptions import HomeAssistantError

from .const import INFO_ALERT_LEVELS

# (kind, action) -> (API method, params builder). The builder gets the item.
ACTIONS = {
    ("app", "start"): ("app.start", lambda i: [i["id"]]),
    ("app", "stop"): ("app.stop", lambda i: [i["id"]]),
    # 25.10 has no app.restart; redeploy recreates the containers
    ("app", "restart"): ("app.redeploy", lambda i: [i["id"]]),
    ("app", "update"): ("app.upgrade", lambda i: [i["id"]]),
    # Custom apps have no catalog upgrade, only newer images
    ("app", "pull"): ("app.pull_images", lambda i: [i["id"], {"redeploy": True}]),
    ("vm", "start"): ("vm.start", lambda i: [i["id"]]),
    ("vm", "stop"): ("vm.stop", lambda i: [i["id"], {"force_after_timeout": True}]),
    ("vm", "restart"): ("vm.restart", lambda i: [i["id"]]),
    ("service", "start"): ("service.control", lambda i: ["START", i["service"]]),
    ("service", "stop"): ("service.control", lambda i: ["STOP", i["service"]]),
    ("service", "restart"): ("service.control", lambda i: ["RESTART", i["service"]]),
    ("cloudsync", "run"): ("cloudsync.sync", lambda i: [i["id"]]),
    ("cloudsync", "abort"): ("cloudsync.abort", lambda i: [i["id"]]),
    ("rsynctask", "run"): ("rsynctask.run", lambda i: [i["id"]]),
    ("rsynctask", "abort"): ("core.job_abort", lambda i: [i["job_id"]]),
    ("cronjob", "run"): ("cronjob.run", lambda i: [i["id"], True]),
    ("replication", "run"): ("replication.run", lambda i: [i["id"]]),
    ("snapshottask", "run"): ("pool.snapshottask.run", lambda i: [i["id"]]),
    ("dataset", "snapshot"): (
        "pool.snapshot.create",
        lambda i: [
            {"dataset": i["id"], "name": f"ha-{datetime.now():%Y-%m-%d_%H-%M-%S}"}
        ],
    ),
    ("pool", "scrub"): ("pool.scrub.run", lambda i: [i["name"], 0]),
    ("alert", "dismiss"): ("alert.dismiss", lambda i: [i["id"]]),
    ("system", "reboot"): ("system.reboot", lambda i: ["Home Assistant panel"]),
    ("system", "shutdown"): ("system.shutdown", lambda i: ["Home Assistant panel"]),
}


def _error_reason(result) -> str | None:
    """Return the message of a JSON-RPC error response."""
    if not (isinstance(result, dict) and "jsonrpc" in result and "error" in result):
        return None

    error = result["error"] or {}
    data = error.get("data") or {}
    return data.get("reason") or error.get("message") or "Unknown error"


def _call(api, method: str, params: list):
    """Call the API and raise on any failure."""
    result = api.query(method, params)
    if not api.connected():
        raise HomeAssistantError(f"Lost the connection to TrueNAS during {method}")
    if reason := _error_reason(result):
        raise HomeAssistantError(reason)
    return result


def rollback_versions(coordinator, uid: str) -> list[str]:
    """Versions an app can be rolled back to. Blocking."""
    if uid not in coordinator.ds["app"]:
        raise HomeAssistantError("That app no longer exists on TrueNAS")
    result = _call(coordinator.api, "app.rollback_versions", [uid])
    if not isinstance(result, list):
        raise HomeAssistantError("TrueNAS did not list any versions")
    return result


def upgrade_summary(coordinator, uid: str) -> dict:
    """What the next update of an app brings. Blocking."""
    if uid not in coordinator.ds["app"]:
        raise HomeAssistantError("That app no longer exists on TrueNAS")
    result = _call(coordinator.api, "app.upgrade_summary", [uid])
    if not isinstance(result, dict):
        raise HomeAssistantError("TrueNAS did not describe the update")
    return {
        "version": result.get("upgrade_human_version") or "",
        "changelog": result.get("changelog") or "",
    }


def run_action(
    coordinator, kind: str, action: str, uid: str | None, version: str | None = None
) -> None:
    """Run one action. Blocking: call from an executor thread.

    Jobs that fail within a few seconds are reported; longer ones keep running.
    """
    # Every info alert of one type; uid is the type
    if (kind, action) == ("alert_group", "dismiss"):
        ids = [
            alert["id"]
            for alert in list(coordinator.ds["alert"].values())
            if alert["klass"] == uid and alert["level"] in INFO_ALERT_LEVELS
        ]
        if not ids:
            raise HomeAssistantError("Those alerts are already cleared")
        for alert_id in ids:
            _call(coordinator.api, "alert.dismiss", [alert_id])
        return

    # SMB and NFS shares have their own API namespaces
    share = kind == "share" and action in ("enable", "disable")
    rollback = (kind, action) == ("app", "rollback")
    if rollback and not version:
        raise HomeAssistantError("Pick a version to roll back to")

    if not (rollback or share) and (kind, action) not in ACTIONS:
        raise HomeAssistantError(f"Unknown action {kind}.{action}")

    item = {}
    if kind != "system":
        # ids arrive as strings; TrueNAS keys can be integers
        item = next(
            (v for k, v in list(coordinator.ds[kind].items()) if str(k) == uid), None
        )
        if item is None:
            raise HomeAssistantError(f"That {kind} no longer exists on TrueNAS")

    if share:
        method = f"sharing.{item['kind'].lower()}.update"
        args = [item["id"], {"enabled": action == "enable"}]
    elif rollback:
        # Version only: rolling back the snapshot would discard newer app data
        method = "app.rollback"
        args = [item["id"], {"app_version": version, "rollback_snapshot": False}]
    else:
        method, params = ACTIONS[(kind, action)]
        args = params(item)
    result = _call(coordinator.api, method, args)

    # A job method returns the job id
    if not isinstance(result, int) or isinstance(result, bool) or kind == "system":
        return

    for _ in range(5):
        time.sleep(1)
        jobs = _call(coordinator.api, "core.get_jobs", [[["id", "=", result]]])
        if not jobs:
            return
        if jobs[0].get("state") == "FAILED":
            raise HomeAssistantError(jobs[0].get("error") or f"{method} failed")
        if jobs[0].get("state") not in ("WAITING", "RUNNING"):
            return
