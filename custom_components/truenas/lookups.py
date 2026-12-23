"""Things fetched only when the panel asks for them. All blocking."""

from __future__ import annotations

import json
import re

from homeassistant.exceptions import HomeAssistantError

from .actions import _call
from .datasets import is_monitored

TASK_QUERIES = {
    "cloudsync": "cloudsync.query",
    "rsynctask": "rsynctask.query",
    "replication": "replication.query",
    "snapshottask": "pool.snapshottask.query",
}
MAX_TEXT = 6000
MAX_SNAPSHOTS = 200


def _item(coordinator, kind: str, uid: str) -> dict:
    item = next(
        (v for k, v in list(coordinator.ds[kind].items()) if str(k) == uid), None
    )
    if item is None:
        raise HomeAssistantError("That no longer exists on TrueNAS")
    return item


def _without_command(text: str, command: str) -> str:
    """A cron command can hold passwords, and TrueNAS repeats it in errors."""
    text = re.sub(r'CronTask ".*" exited', "The command exited", text, flags=re.DOTALL)
    # This line repeats the command and the output already shown above it
    text = text.split("Executed CronTask - ")[0]
    if len(command) > 3:
        text = text.replace(command, "[command]")
    return text


def task_error(coordinator, kind: str, uid: str) -> dict:
    """Why a task's last run failed."""
    if kind != "cronjob" and kind not in TASK_QUERIES:
        raise HomeAssistantError("Unknown kind of task")
    task_id = _item(coordinator, kind, uid)["id"]
    command = ""

    if kind == "cronjob":
        jobs = _call(
            coordinator.api, "core.get_jobs", [[["method", "=", "cronjob.run"]]]
        )
        job = max(
            (j for j in jobs or [] if (j.get("arguments") or [None])[0] == task_id),
            key=lambda j: j.get("id", 0),
            default={},
        )
        entries = _call(coordinator.api, "cronjob.query", [[["id", "=", task_id]]])
        command = (entries[0].get("command") or "") if entries else ""
        state = {}
    else:
        entries = _call(
            coordinator.api, TASK_QUERIES[kind], [[["id", "=", task_id]]]
        )
        entry = entries[0] if entries else {}
        job = entry.get("job") or {}
        state = entry.get("state") if isinstance(entry.get("state"), dict) else {}

    error = str(job.get("error") or state.get("error") or state.get("reason") or "")
    log = str(job.get("logs_excerpt") or "")
    if kind == "cronjob":
        error = _without_command(error, command)
        log = _without_command(log, command)
    return {"error": error[-MAX_TEXT:], "log": log[-MAX_TEXT:]}


def app_logs(coordinator, uid: str, container_id: str) -> str:
    """The last lines one container wrote."""
    app = _item(coordinator, "app", uid)
    containers = app.get("details", {}).get("containers", [])
    if not any(c["id"] == container_id for c in containers):
        raise HomeAssistantError("That container no longer exists")

    args = {"app_name": app["id"], "container_id": container_id, "tail_lines": 200}
    events = coordinator.api.stream(
        f"app.container_log_follow:{json.dumps(args)}", limit=1000
    )
    lines = [str(event.get("data", "")).rstrip("\n") for event in events]
    # Terminal colour codes
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", "\n".join(lines))[-20000:]


def app_stats(coordinator) -> dict[str, dict]:
    """CPU, memory and network use of each app."""
    events = coordinator.api.stream(f'app.stats:{json.dumps({"interval": 2})}', limit=1)
    stats = {}
    for app in events[0] if events else []:
        networks = app.get("networks") or []
        stats[app["app_name"]] = {
            "cpu": round(app.get("cpu_usage") or 0, 1),
            "memory": app.get("memory") or 0,
            "rx": sum(n.get("rx_bytes", 0) for n in networks),
            "tx": sum(n.get("tx_bytes", 0) for n in networks),
        }
    return stats


def _dataset(coordinator, uid: str) -> str:
    dataset_id = _item(coordinator, "dataset", uid)["id"]
    if not is_monitored(coordinator.config_entry.options, dataset_id):
        raise HomeAssistantError("That dataset is not monitored")
    return dataset_id


def _number(properties: dict, name: str) -> int:
    value = (properties.get(name) or {}).get("rawvalue")
    return int(value) if str(value).isdigit() else 0


def snapshots(coordinator, uid: str) -> dict:
    """A dataset's snapshots, newest first."""
    dataset_id = _dataset(coordinator, uid)
    result = _call(
        coordinator.api,
        "pool.snapshot.query",
        [
            [["dataset", "=", dataset_id]],
            {"extra": {"properties": ["creation", "used"]}},
        ],
    )
    if not isinstance(result, list):
        raise HomeAssistantError("TrueNAS did not list any snapshots")

    items = [
        {
            "id": s["id"],
            "name": s["id"].split("@", 1)[-1],
            "created": _number(s.get("properties") or {}, "creation"),
            "used": _number(s.get("properties") or {}, "used"),
        }
        for s in result
    ]
    items.sort(key=lambda s: (s["created"], s["name"]), reverse=True)
    return {"total": len(items), "snapshots": items[:MAX_SNAPSHOTS]}


def delete_snapshot(coordinator, uid: str, snapshot: str) -> None:
    """Delete one snapshot of a dataset."""
    if not snapshot.startswith(f"{_dataset(coordinator, uid)}@"):
        raise HomeAssistantError("That snapshot belongs to another dataset")
    _call(coordinator.api, "pool.snapshot.delete", [snapshot])
