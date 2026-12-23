"""Details and uptime for apps."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

# TrueNAS boot time is worked out from the uptime, so it wobbles slightly
BOOT_SLACK = timedelta(seconds=90)


def _web(url) -> str:
    return url if isinstance(url, str) and url.startswith(("http://", "https://")) else ""


def app_details(raw: dict) -> dict:
    """The parts of an app.query result worth showing.

    Never add the app's config or environment: they hold passwords.
    """
    workloads = raw.get("active_workloads") or {}
    metadata = raw.get("metadata") or {}

    containers = [
        {
            "name": c.get("service_name") or "",
            "image": c.get("image") or "",
            "state": c.get("state") or "",
            "id": c.get("id") or "",
        }
        for c in workloads.get("container_details") or []
    ]

    # IPv4 and IPv6 bindings repeat the same port
    ports = {
        (host["host_port"], port.get("container_port"), port.get("protocol"))
        for port in workloads.get("used_ports") or []
        for host in port.get("host_ports") or []
    }

    volumes = [
        {
            "source": v.get("source") or "",
            "destination": v.get("destination") or "",
            "readonly": v.get("mode") == "ro",
            "type": v.get("type") or "",
        }
        for v in workloads.get("volumes") or []
    ]

    return {
        "containers": sorted(containers, key=lambda c: c["name"]),
        "ports": [
            {"host": host, "container": container, "protocol": protocol}
            for host, container, protocol in sorted(ports, key=str)
        ],
        "volumes": sorted(volumes, key=lambda v: v["destination"]),
        "networks": sorted(n["Name"] for n in workloads.get("networks") or [] if n.get("Name")),
        "description": metadata.get("description") or "",
        "train": metadata.get("train") or "",
        "home": _web(metadata.get("home")),
        "sources": [s for s in metadata.get("sources") or [] if _web(s)],
        "notes": raw.get("notes") or "",
    }


class UptimeTracker:
    """When each app started running.

    TrueNAS doesn't report it, so it is noted when an app is first seen running.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry_id}.uptime")
        self._apps: dict[str, dict] | None = None

    async def async_update(self, apps: dict[str, dict], boot: datetime | None) -> None:
        """Set since and since_exact on every running app."""
        if self._apps is None:
            self._apps = await self._store.async_load() or {}

        now = dt_util.utcnow().replace(microsecond=0)
        seen = {}
        for uid, app in apps.items():
            key = str(uid)
            record = self._apps.get(key)
            state = app.get("state")
            containers = sorted(c["id"] for c in app.get("details", {}).get("containers", []))

            if state in ("STOPPED", "CRASHED"):
                # Seen down, so the next start time is known
                record = {"since": None}
            elif state == "RUNNING":
                since = record and record.get("since")
                if record is None:
                    record = {"since": now.isoformat(), "exact": False}
                elif not since:
                    record = {"since": now.isoformat(), "exact": True}
                elif boot and boot - BOOT_SLACK > dt_util.parse_datetime(since):
                    record = {"since": now.isoformat(), "exact": False}
                elif record.get("containers") != containers:
                    # Recreated: a restart or an update
                    record = {"since": now.isoformat(), "exact": True}
                record["containers"] = containers

            if record is not None:
                seen[key] = record
            running = state == "RUNNING"
            app["since"] = record["since"] if running else None
            app["since_exact"] = bool(running and record["exact"])

        if seen != self._apps:
            self._apps = seen
            await self._store.async_save(seen)
