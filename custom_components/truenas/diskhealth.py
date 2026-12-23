"""Disk health: ZFS error counts, plus SMART data from Scrutiny if set up."""

from __future__ import annotations

import asyncio
from logging import getLogger
import time

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = getLogger(__name__)

# Scrutiny's collector runs daily, so asking every minute is pointless
SCRUTINY_INTERVAL = 3600
TIMEOUT = aiohttp.ClientTimeout(total=10)

# Scrutiny attribute id -> our name. SATA ids are numbers, NVMe ones are words.
ATTRIBUTES = {
    "5": "reallocated",
    "197": "pending",
    "198": "uncorrectable",
    "media_errors": "media_errors",
    "percentage_used": "wear",
}
BAD_SECTORS = ("reallocated", "pending", "uncorrectable", "media_errors")


def zfs_errors(pools: list) -> dict[str, dict]:
    """Return {disk name: its state and error counts} from pool topologies."""
    disks: dict[str, dict] = {}

    def walk(pool: str, vdev: dict) -> None:
        for child in vdev.get("children") or []:
            walk(pool, child)

        if name := vdev.get("disk"):
            stats = vdev.get("stats") or {}
            disks[name] = {
                "pool": pool,
                "state": vdev.get("status") or "UNKNOWN",
                "read_errors": stats.get("read_errors", 0),
                "write_errors": stats.get("write_errors", 0),
                "checksum_errors": stats.get("checksum_errors", 0),
            }

    for pool in pools:
        for vdevs in (pool.get("topology") or {}).values():
            for vdev in vdevs or []:
                walk(pool.get("name", ""), vdev)

    return disks


class Scrutiny:
    """Read SMART results from a Scrutiny web server."""

    def __init__(self, hass: HomeAssistant, url: str) -> None:
        """Initialize with the server address."""
        self.hass = hass
        self.url = url.rstrip("/")
        self.reachable = True
        self._smart: dict[str, dict] = {}
        self._fetched = 0.0

    async def _get(self, path: str) -> dict:
        session = async_get_clientsession(self.hass)
        async with session.get(f"{self.url}{path}", timeout=TIMEOUT) as response:
            response.raise_for_status()
            return (await response.json(content_type=None))["data"]

    async def async_smart(self, serials: set[str]) -> dict[str, dict]:
        """Return {serial: SMART data}, keeping the last answer on failure."""
        if self._smart and time.monotonic() - self._fetched < SCRUTINY_INTERVAL:
            return self._smart

        try:
            summary = (await self._get("/api/summary"))["summary"]
            found = {}
            for wwn, entry in summary.items():
                device = entry["device"]
                serial = device.get("serial_number")
                if serial not in serials or device.get("archived"):
                    continue

                results = (await self._get(f"/api/device/{wwn}/details")).get(
                    "smart_results"
                )
                attrs = (results[0].get("attrs") or {}) if results else {}
                smart = entry.get("smart") or {}
                data = {
                    "status": device.get("device_status", 0),
                    "power_on_hours": smart.get("power_on_hours"),
                    "checked": smart.get("collector_date"),
                }
                for key, name in ATTRIBUTES.items():
                    if attr := attrs.get(key):
                        data[name] = attr.get("raw_value", attr.get("value"))
                found[serial] = data
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError,
                TypeError, AttributeError) as err:
            if self.reachable:
                _LOGGER.warning("Could not read Scrutiny at %s: %s", self.url, err)
            self.reachable = False
            return self._smart

        self.reachable = True
        self._smart = found
        self._fetched = time.monotonic()
        return found


def judge(health: dict) -> tuple[str, list[str]]:
    """Return ("good" | "warn" | "bad", reasons)."""
    bad, warn = [], []
    zfs = health.get("zfs")
    if zfs:
        if zfs["state"] != "ONLINE":
            bad.append(f"{zfs['state']} in pool {zfs['pool']}")
        errors = zfs["read_errors"] + zfs["write_errors"] + zfs["checksum_errors"]
        if errors:
            warn.append(f"{errors} ZFS errors")

    smart = health.get("smart") or {}
    if smart.get("status"):
        bad.append("failed its SMART health check")
    for name in BAD_SECTORS:
        if smart.get(name):
            warn.append(f"{smart[name]} {name.replace('_', ' ')}")

    return ("bad" if bad else "warn" if warn else "good"), bad + warn
