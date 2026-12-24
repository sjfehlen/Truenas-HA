"""TrueNAS Controller."""

from __future__ import annotations

import asyncio
import logging

from datetime import datetime, timedelta, timezone

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from homeassistant.const import (
    CONF_API_KEY,
    CONF_HOST,
    CONF_NAME,
    CONF_VERIFY_SSL,
)

from .api import TrueNASAPI
from .appinfo import UptimeTracker, app_details
from .apiparser import parse_api, utc_from_timestamp
from .const import CONF_REFRESH, CONF_SCRUTINY_URL, DEFAULTS, DOMAIN
from .diskhealth import Scrutiny, judge, zfs_errors
from .helper import parse_update_status

_LOGGER = logging.getLogger(__name__)


# ---------------------------
#   TrueNASControllerData
# ---------------------------
class TrueNASCoordinator(DataUpdateCoordinator[None]):
    """TrueNASCoordinator Class."""

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry):
        """Initialize TrueNASCoordinator."""
        self.hass = hass
        self.config_entry: ConfigEntry = config_entry

        super().__init__(
            self.hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=config_entry.options.get(CONF_REFRESH, DEFAULTS[CONF_REFRESH])
            ),
        )

        self.name = config_entry.data[CONF_NAME]
        self.host = config_entry.data[CONF_HOST]

        self.ds = {
            "interface": {},
            "disk": {},
            "pool": {},
            "dataset": {},
            "system_info": {},
            "service": {},
            "vm": {},
            "cloudsync": {},
            "rsynctask": {},
            "replication": {},
            "snapshottask": {},
            "app": {},
            "alert": {},
            "share": {},
            "cronjob": {},
        }
        # Data paths whose latest query succeeded; only these can show orphans
        self.loaded: set[str] = set()

        self.api = TrueNASAPI(
            config_entry.data[CONF_HOST],
            config_entry.data[CONF_API_KEY],
            config_entry.data[CONF_VERIFY_SSL],
        )

        url = config_entry.options.get(CONF_SCRUTINY_URL, "").strip()
        self.scrutiny = Scrutiny(hass, url) if url else None
        self.uptime = UptimeTracker(hass, config_entry.entry_id)
        self.ups: dict | None = None
        # Live app use, shared by every open panel
        self.stats: tuple[float, dict] = (0.0, {})
        self.stats_lock = asyncio.Lock()
        self._zfs_disks: dict[str, dict] = {}
        self._systemstats_errored = []
        self.datasets_hass_device_id = None
        self.last_updatecheck_update = datetime(1970, 1, 1)

        self._is_virtual = False
        self._version_major = 0
        self._version_minor = 0

    # ---------------------------
    #   connected
    # ---------------------------
    def connected(self) -> bool:
        """Return connected state."""
        return self.api.connected()

    # ---------------------------
    #   _async_update_data
    # ---------------------------
    async def _async_update_data(self):
        """Update TrueNAS data."""
        if not self.api.connected():
            await self.hass.async_add_executor_job(self.api.connect)

        jobs = [
            self.get_systeminfo,
            self.get_systemstats,
            self.get_service,
            self.get_disk,
            self.get_dataset,
            self.get_pool,
            self.get_vm,
            self.get_cloudsync,
            self.get_rsynctask,
            self.get_replication,
            self.get_snapshottask,
            self.get_app,
            self.get_alerts,
            self.get_ups,
            self.get_shares,
            self.get_cronjob,
        ]

        for job in jobs:
            if self.api.connected():
                await self.hass.async_add_executor_job(job)

        delta = datetime.now().replace(microsecond=0) - self.last_updatecheck_update
        if self.api.connected() and delta.total_seconds() > 60 * 60 * 12:
            await self.hass.async_add_executor_job(self.get_updatecheck)
            self.last_updatecheck_update = datetime.now().replace(microsecond=0)

        if not self.api.connected():
            raise UpdateFailed("TrueNas Disconnected")

        await self.async_update_disk_health()
        if "app" in self.loaded:
            boot = self.ds["system_info"].get("uptimeEpoch")
            await self.uptime.async_update(
                self.ds["app"], boot if isinstance(boot, datetime) else None
            )
        return self.ds

    # ---------------------------
    #   async_update_disk_health
    # ---------------------------
    async def async_update_disk_health(self) -> None:
        """Combine what ZFS and Scrutiny say about each disk."""
        disks = list(self.ds["disk"].values())
        smart = {}
        if self.scrutiny:
            smart = await self.scrutiny.async_smart({d["serial"] for d in disks})

        for disk in disks:
            health = {
                "zfs": self._zfs_disks.get(disk["name"]),
                "smart": smart.get(disk["serial"]),
            }
            health["level"], health["reasons"] = judge(health)
            disk["health"] = health

    # ---------------------------
    #   _fetch
    # ---------------------------
    def _fetch(self, path: str, method: str, key: str) -> list | None:
        """Query a list and drop items TrueNAS no longer reports.

        Returns None, keeping the previous data, when the query failed.
        """
        source = self.api.query(method)
        if not isinstance(source, list):
            self.loaded.discard(path)
            return None

        self._prune(path, {entry.get(key) for entry in source})
        return source

    def _prune(self, path: str, keep: set) -> None:
        """Remove items not in keep and mark the path as loaded."""
        for uid in [uid for uid in self.ds[path] if uid not in keep]:
            del self.ds[path][uid]

        self.loaded.add(path)

    # ---------------------------
    #   get_alerts
    # ---------------------------
    def get_alerts(self) -> None:
        """Get active alerts from TrueNAS (shown in the panel)."""
        source = self.api.query("alert.list")
        if not isinstance(source, list):
            self.loaded.discard("alert")
            return
        self.loaded.add("alert")

        self.ds["alert"] = {
            alert.get("uuid"): {
                "id": alert.get("uuid"),
                "klass": alert.get("klass") or "Other",
                "level": alert.get("level", ""),
                "message": alert.get("formatted") or alert.get("text", ""),
            }
            for alert in source
            if not alert.get("dismissed")
        }

    # ---------------------------
    #   get_ups
    # ---------------------------
    def get_ups(self) -> None:
        """Get battery charge, runtime and load when the UPS service runs."""
        if not any(
            s.get("service") == "ups" and s.get("running")
            for s in self.ds["service"].values()
        ):
            self.ups = None
            return

        now = int(datetime.now().timestamp())
        graphs = {"upscharge": "charge", "upsruntime": "runtime", "upsload": "load"}
        result = self.api.query(
            "reporting.netdata_get_data",
            [
                [{"name": name} for name in graphs],
                {"start": now - 120, "end": now - 30, "aggregate": True},
            ],
        )
        ups = {"charge": None, "runtime": None, "load": None}
        for graph in result if isinstance(result, list) else []:
            means = (graph.get("aggregations") or {}).get("mean") or {}
            value = next((v for k, v in means.items() if k != "time"), None)
            if graph.get("name") in graphs and value is not None:
                ups[graphs[graph["name"]]] = round(value)

        klasses = {a["klass"] for a in self.ds["alert"].values()}
        ups["status"] = (
            "Battery low" if "UPSBatteryLow" in klasses
            else "On battery" if "UPSOnBattery" in klasses
            else "Not responding" if "UPSCommbad" in klasses
            else "On mains power"
        )
        ups["replace_battery"] = "UPSReplbatt" in klasses
        self.ups = ups

    # ---------------------------
    #   get_shares
    # ---------------------------
    def get_shares(self) -> None:
        """Get SMB and NFS shares (listed in the panel)."""
        shares = {}
        for kind, method in (("SMB", "sharing.smb.query"), ("NFS", "sharing.nfs.query")):
            source = self.api.query(method)
            if not isinstance(source, list):
                # Keep what we had, for example without permission for this kind
                shares |= {
                    k: v for k, v in self.ds["share"].items() if v["kind"] == kind
                }
                continue

            for share in source:
                path = share.get("path", "")
                shares[f"{kind}-{share.get('id')}"] = {
                    "id": share.get("id"),
                    "kind": kind,
                    "name": share.get("name") or path.rsplit("/", 1)[-1],
                    "path": path,
                    "enabled": bool(share.get("enabled", True)),
                    "readonly": bool(share.get("readonly", share.get("ro", False))),
                    "comment": share.get("comment", ""),
                }

        self.ds["share"] = shares

    # ---------------------------
    #   get_cronjob
    # ---------------------------
    def get_cronjob(self) -> None:
        """Get cron jobs and how their last run went.

        Scheduled runs go through the cronjob.run job, so their result is in the
        job list. TrueNAS forgets jobs when it restarts.
        """
        source = self._fetch("cronjob", "cronjob.query", "id")
        if source is None:
            return

        jobs = self.api.query("core.get_jobs", [[["method", "=", "cronjob.run"]]])
        latest = {}
        for job in sorted(
            jobs if isinstance(jobs, list) else [], key=lambda j: j.get("id", 0)
        ):
            if args := job.get("arguments"):
                latest[args[0]] = job

        cronjobs = {}
        for entry in source:
            uid = entry["id"]
            schedule = entry.get("schedule") or {}
            # The command is left out: it can hold passwords
            item = {
                "id": uid,
                "name": entry.get("description") or f"Cron job {uid}",
                "enabled": bool(entry.get("enabled")),
                "schedule": " ".join(
                    str(schedule.get(k, "*"))
                    for k in ("minute", "hour", "dom", "month", "dow")
                ),
                "state": "unknown",
                "time_finished": None,
            }
            old = self.ds["cronjob"].get(uid, {})
            item["state"] = old.get("state", item["state"])
            item["time_finished"] = old.get("time_finished")
            if job := latest.get(uid):
                item["state"] = job.get("state", "unknown")
                finished = (job.get("time_finished") or {}).get("$date")
                if finished:
                    item["time_finished"] = datetime.fromtimestamp(
                        finished / 1000, timezone.utc
                    )
            cronjobs[uid] = item

        self.ds["cronjob"] = cronjobs

    # ---------------------------
    #   get_systeminfo
    # ---------------------------
    def get_systeminfo(self) -> None:
        """Get system info from TrueNAS."""
        self.ds["system_info"] = parse_api(
            data=self.ds["system_info"],
            source=self.api.query("system.info"),
            vals=[
                {"name": "version", "default": "unknown"},
                {"name": "hostname", "default": "unknown"},
                {"name": "uptime_seconds", "default": 0},
                {"name": "system_serial", "default": "unknown"},
                {"name": "system_product", "default": "unknown"},
                {"name": "system_manufacturer", "default": "unknown"},
                {"name": "physmem", "default": 0},
            ],
            ensure_vals=[
                {"name": "uptimeEpoch", "default": 0},
                {"name": "cpu_temperature", "default": 0.0},
                {"name": "load_shortterm", "default": 0.0},
                {"name": "load_midterm", "default": 0.0},
                {"name": "load_longterm", "default": 0.0},
                {"name": "cpu_interrupt", "default": 0.0},
                {"name": "cpu_system", "default": 0.0},
                {"name": "cpu_user", "default": 0.0},
                {"name": "cpu_nice", "default": 0.0},
                {"name": "cpu_idle", "default": 0.0},
                {"name": "cpu_usage", "default": 0.0},
                {"name": "cache_size-arc_value", "default": 0.0},
                {"name": "memory-used_value", "default": 0.0},
                {"name": "memory-free_value", "default": 0.0},
                {"name": "memory-cached_value", "default": 0.0},
                {"name": "memory-buffered_value", "default": 0.0},
                {"name": "memory-total_value", "default": 0.0},
                {"name": "memory-usage_percent", "default": 0},
                {"name": "update_available", "type": "bool", "default": False},
            ],
        )
        if not self.api.connected():
            return

        if not self.ds["system_info"]["update_available"]:
            self.ds["system_info"]["update_version"] = self.ds["system_info"]["version"]

        if not self._version_major:
            self._version_major = int(
                self.ds["system_info"]
                .get("version")
                .removeprefix("TrueNAS-")
                .removeprefix("SCALE-")
                .split(".")[0]
            )

        if not self._version_minor:
            self._version_minor = int(
                self.ds["system_info"]
                .get("version")
                .removeprefix("TrueNAS-")
                .removeprefix("SCALE-")
                .split(".")[1]
            )

        self._is_virtual = self.ds["system_info"]["system_manufacturer"] in [
            "QEMU",
            "VMware, Inc.",
            "Microsoft Corporation",
            "Xen",
        ] or self.ds["system_info"]["system_product"] in [
            "VirtualBox",
            "Virtual Machine",
        ]

        if self.ds["system_info"]["uptime_seconds"] > 0:
            now = datetime.now().replace(microsecond=0)
            uptime_tm = datetime.timestamp(
                now - timedelta(seconds=int(self.ds["system_info"]["uptime_seconds"]))
            )
            self.ds["system_info"]["uptimeEpoch"] = utc_from_timestamp(uptime_tm)

        interfaces = self._fetch("interface", "interface.query", "id")
        if interfaces is None:
            return

        self.ds["interface"] = parse_api(
            data=self.ds["interface"],
            source=interfaces,
            key="id",
            vals=[
                {"name": "id", "default": "unknown"},
                {"name": "name", "default": "unknown"},
                {"name": "description", "default": "unknown"},
                {"name": "mtu", "default": "unknown"},
                {
                    "name": "link_state",
                    "source": "state/link_state",
                    "default": "unknown",
                },
                {
                    "name": "active_media_type",
                    "source": "state/active_media_type",
                    "default": "unknown",
                },
                {
                    "name": "active_media_subtype",
                    "source": "state/active_media_subtype",
                    "default": "unknown",
                },
                {
                    "name": "link_address",
                    "source": "state/link_address",
                    "default": "unknown",
                },
            ],
            ensure_vals=[
                {"name": "rx", "default": 0},
                {"name": "tx", "default": 0},
            ],
        )

    # ---------------------------
    #   get_updatecheck
    # ---------------------------
    def get_updatecheck(self) -> None:
        parsed = parse_update_status(self.api.query("update.status"))

        if not self.api.connected() or parsed is None:
            return

        update_available, update_version = parsed
        self.ds["system_info"]["update_available"] = update_available
        self.ds["system_info"]["update_version"] = (
            update_version or self.ds["system_info"]["version"]
        )

    # ---------------------------
    #   get_systemstats
    # ---------------------------
    def get_systemstats(self) -> None:
        """Get system statistics."""
        report_epoch = int(datetime.now().replace(microsecond=0).timestamp())
        tmp_graphs = [
            {"name": "load"},
            {"name": "cputemp"},
            {"name": "cpu"},
            {"name": "arcsize"},
            {"name": "memory"},
        ]

        for uid, vals in self.ds["interface"].items():
            tmp_graphs.append({"name": "interface", "identifier": uid})

        if self._is_virtual:
            tmp_graphs.remove({"name": "cputemp"})

        for tmp in tmp_graphs:
            if tmp["name"] in self._systemstats_errored:
                tmp_graphs.remove(tmp)

        if not tmp_graphs:
            return

        tmp_params = [
            tmp_graphs,
            {
                "start": report_epoch - 30,
                "end": report_epoch - 90,
                "aggregate": True,
            },
        ]

        reporting_path = "reporting.netdata_get_data"

        tmp_graph = self.api.query(
            reporting_path,
            params=tmp_params,
        )

        if not isinstance(tmp_graph, list):
            if self.api.error == 500:
                for tmp in tmp_params["graphs"]:
                    tmp_params2 = {
                        [tmp],
                        {
                            "start": report_epoch - 30,
                            "end": report_epoch - 90,
                            "aggregate": "true",
                        },
                    }

                    tmp2 = self.api.query(
                        reporting_path,
                        params=tmp_params2,
                    )
                    if not isinstance(tmp2, list) and self.api.error == 500:
                        self._systemstats_errored.append(tmp["name"])

                _LOGGER.warning(
                    "TrueNAS %s fetching following graphs failed, check your NAS: %s",
                    self.host,
                    self._systemstats_errored,
                )
                self.get_systemstats()

            return

        for i in range(len(tmp_graph)):
            if "name" not in tmp_graph[i]:
                continue

            # CPU temperature
            if tmp_graph[i]["name"] == "cputemp":
                if "aggregations" in tmp_graph[i]:
                    self.ds["system_info"]["cpu_temperature"] = round(
                        max(tmp_graph[i]["aggregations"]["mean"].values()), 2
                    )
                else:
                    self.ds["system_info"]["cpu_temperature"] = 0.0

            # CPU load
            if tmp_graph[i]["name"] == "load":
                tmp_arr = ("shortterm", "midterm", "longterm")
                self._systemstats_process(tmp_arr, tmp_graph[i], "load")

            # CPU usage
            if tmp_graph[i]["name"] == "cpu":
                tmp_arr = "cpu"
                self._systemstats_process(tmp_arr, tmp_graph[i], "cpu")
                self.ds["system_info"]["cpu_usage"] = round(
                    self.ds["system_info"]["cpu_cpu"], 2
                )

            # Interface
            if tmp_graph[i]["name"] == "interface":
                tmp_etc = tmp_graph[i]["identifier"]
                if tmp_etc in self.ds["interface"]:
                    tmp_graph[i]["legend"] = [
                        tmp.replace("received", "rx") for tmp in tmp_graph[i]["legend"]
                    ]
                    tmp_graph[i]["legend"] = [
                        tmp.replace("sent", "tx") for tmp in tmp_graph[i]["legend"]
                    ]
                    tmp_graph[i]["aggregations"]["mean"] = {
                        k.replace("received", "rx"): v
                        for k, v in tmp_graph[i]["aggregations"]["mean"].items()
                    }
                    tmp_graph[i]["aggregations"]["mean"] = {
                        k.replace("sent", "tx"): v
                        for k, v in tmp_graph[i]["aggregations"]["mean"].items()
                    }

                    tmp_arr = ("rx", "tx")
                    if "aggregations" in tmp_graph[i]:
                        for e in range(len(tmp_graph[i]["legend"])):
                            tmp_var = tmp_graph[i]["legend"][e]
                            if tmp_var in tmp_arr:
                                tmp_val = (
                                    tmp_graph[i]["aggregations"]["mean"][tmp_var] or 0.0
                                    if tmp_var in tmp_graph[i]["aggregations"]["mean"]
                                    else 0.0
                                )
                                self.ds["interface"][tmp_etc][tmp_var] = round(
                                    (tmp_val * 0.12207), 2
                                )

                    else:
                        for tmp_load in tmp_arr:
                            self.ds["interface"][tmp_etc][tmp_load] = 0.0

            # memory
            if tmp_graph[i]["name"] == "memory":
                tmp_arr = "available"
                self.ds["system_info"]["memory-total_value"] = round(
                    self.ds["system_info"]["physmem"]
                )

                self._systemstats_process(tmp_arr, tmp_graph[i], "memory")
                if self.ds["system_info"]["memory-total_value"] > 0:
                    self.ds["system_info"]["memory-usage_percent"] = round(
                        100
                        * (
                            float(self.ds["system_info"]["memory-total_value"])
                            - float(self.ds["system_info"]["memory-free_value"])
                        )
                        / float(self.ds["system_info"]["memory-total_value"])
                    )

            # arcsize
            if tmp_graph[i]["name"] == "arcsize":
                tmp_arr = "arc_size"
                self._systemstats_process(tmp_arr, tmp_graph[i], "arcsize")

    # ---------------------------
    #   _systemstats_process
    # ---------------------------
    def _systemstats_process(self, arr, graph, t) -> None:
        if "aggregations" in graph:
            for e in range(len(graph["legend"])):
                tmp_var = graph["legend"][e]
                if tmp_var in arr:
                    e = tmp_var

                    tmp_val = graph["aggregations"]["mean"][e] or 0.0
                    if t == "memory":
                        if tmp_var == "available":
                            self.ds["system_info"]["memory-free_value"] = round(tmp_val)
                    elif t == "cpu":
                        self.ds["system_info"][f"cpu_{tmp_var}"] = round(tmp_val, 2)
                    elif t == "load":
                        self.ds["system_info"][f"load_{tmp_var}"] = round(tmp_val, 2)
                    elif t == "arcsize":
                        self.ds["system_info"]["cache_size-arc_value"] = round(
                            tmp_val, 2
                        )
                    else:
                        self.ds["system_info"][tmp_var] = round(tmp_val, 2)
        else:
            for tmp_load in arr:
                if t == "cpu":
                    self.ds["system_info"][f"cpu_{tmp_load}"] = 0.0
                else:
                    self.ds["system_info"][tmp_load] = 0.0

    # ---------------------------
    #   get_service
    # ---------------------------
    def get_service(self) -> None:
        """Get service info from TrueNAS."""
        source = self._fetch("service", "service.query", "id")
        if source is None:
            return

        self.ds["service"] = parse_api(
            data=self.ds["service"],
            source=source,
            key="id",
            vals=[
                {"name": "id", "default": 0},
                {"name": "service", "default": "unknown"},
                {"name": "enable", "type": "bool", "default": False},
                {"name": "state", "default": "unknown"},
            ],
            ensure_vals=[
                {"name": "running", "type": "bool", "default": False},
            ],
        )

        for uid, vals in self.ds["service"].items():
            self.ds["service"][uid]["running"] = vals["state"] == "RUNNING"

    # ---------------------------
    #   get_pool
    # ---------------------------
    def get_pool(self) -> None:
        """Get pools from TrueNAS."""
        pools = self.api.query("pool.query")
        boot = self.api.query("boot.get_state")
        if not isinstance(pools, list) or not (isinstance(boot, dict) and "name" in boot):
            self.loaded.discard("pool")
            return

        self._prune("pool", {pool.get("guid") for pool in pools} | {boot["name"]})
        self._zfs_disks = zfs_errors([*pools, boot])

        self.ds["pool"] = parse_api(
            data=self.ds["pool"],
            source=pools,
            key="guid",
            vals=[
                {"name": "guid", "default": 0},
                {"name": "id", "default": 0},
                {"name": "name", "default": "unknown"},
                {"name": "path", "default": "unknown"},
                {"name": "status", "default": "unknown"},
                {"name": "healthy", "type": "bool", "default": False},
                {"name": "is_decrypted", "type": "bool", "default": False},
                {
                    "name": "autotrim",
                    "source": "autotrim/parsed",
                    "type": "bool",
                    "default": False,
                },
                {
                    "name": "scan_function",
                    "source": "scan/function",
                    "default": "unknown",
                },
                {"name": "scrub_state", "source": "scan/state", "default": "unknown"},
                {
                    "name": "scrub_start",
                    "source": "scan/start_time/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {
                    "name": "scrub_end",
                    "source": "scan/end_time/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {
                    "name": "scrub_secs_left",
                    "source": "scan/total_secs_left",
                    "default": 0,
                },
            ],
            ensure_vals=[
                {"name": "available", "default": 0.0},
                {"name": "total", "default": 0.0},
                {"name": "usage", "default": 0.0},
            ],
        )

        self.ds["pool"] = parse_api(
            data=self.ds["pool"],
            source=boot,
            key="name",
            vals=[
                {"name": "guid", "default": "boot-pool"},
                {"name": "id", "default": "boot-pool"},
                {"name": "name", "default": "unknown"},
                {"name": "path", "default": "unknown"},
                {"name": "status", "default": "unknown"},
                {"name": "healthy", "type": "bool", "default": False},
                {"name": "is_decrypted", "type": "bool", "default": False},
                {
                    "name": "autotrim",
                    "source": "autotrim/parsed",
                    "type": "bool",
                    "default": False,
                },
                {"name": "root_dataset"},
                {
                    "name": "root_dataset_available",
                    "source": "root_dataset/properties/available/parsed",
                    "default": 0,
                },
                {
                    "name": "root_dataset_used",
                    "source": "root_dataset/properties/used/parsed",
                    "default": 0,
                },
                {
                    "name": "scan_function",
                    "source": "scan/function",
                    "default": "unknown",
                },
                {"name": "scrub_state", "source": "scan/state", "default": "unknown"},
                {
                    "name": "scrub_start",
                    "source": "scan/start_time/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {
                    "name": "scrub_end",
                    "source": "scan/end_time/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {
                    "name": "scrub_secs_left",
                    "source": "scan/total_secs_left",
                    "default": 0,
                },
                {"name": "allocated", "default": 0},
                {"name": "free", "default": 0},
            ],
            ensure_vals=[
                {"name": "available", "default": 0.0},
                {"name": "total", "default": 0.0},
                {"name": "usage", "default": 0.0},
            ],
        )
        if not self.api.connected():
            return

        tmp_dataset_available = {}
        tmp_dataset_total = {}
        for uid, vals in self.ds["dataset"].items():
            tmp_dataset_available[self.ds["dataset"][uid]["mountpoint"]] = vals[
                "available"
            ]

            tmp_dataset_total[self.ds["dataset"][uid]["mountpoint"]] = (
                vals["available"] + vals["used"]
            )

        for uid, vals in self.ds["pool"].items():
            if vals["path"] in tmp_dataset_available:
                self.ds["pool"][uid]["available"] = tmp_dataset_available[vals["path"]]

            if vals["path"] in tmp_dataset_total:
                self.ds["pool"][uid]["total"] = tmp_dataset_total[vals["path"]]

            if vals["name"] in ["boot-pool", "freenas-boot"]:
                self.ds["pool"][uid]["available"] = vals["free"]
                self.ds["pool"][uid]["total"] = vals["free"] + vals["allocated"]

                self.ds["pool"][uid].pop("root_dataset")

            if self.ds["pool"][uid]["total"] > 0:
                self.ds["pool"][uid]["usage"] = round(
                    (
                        (
                            self.ds["pool"][uid]["total"]
                            - self.ds["pool"][uid]["available"]
                        )
                        / self.ds["pool"][uid]["total"]
                    )
                    * 100
                )
            else:
                self.ds["pool"][uid]["usage"] = 0

    # ---------------------------
    #   get_dataset
    # ---------------------------
    def get_dataset(self) -> None:
        """Get datasets from TrueNAS."""
        source = self._fetch("dataset", "pool.dataset.query", "id")
        if source is None:
            return

        self.ds["dataset"] = parse_api(
            data=self.ds["dataset"],
            source=source,
            key="id",
            vals=[
                {"name": "id", "default": "unknown"},
                {"name": "type", "default": "unknown"},
                {"name": "name", "default": "unknown"},
                {"name": "pool", "default": "unknown"},
                {"name": "mountpoint", "default": "unknown"},
                {"name": "comments", "source": "comments/parsed", "default": ""},
                {
                    "name": "deduplication",
                    "source": "deduplication/parsed",
                    "type": "bool",
                    "default": False,
                },
                {
                    "name": "atime",
                    "source": "atime/parsed",
                    "type": "bool",
                    "default": False,
                },
                {
                    "name": "casesensitivity",
                    "source": "casesensitivity/parsed",
                    "default": "unknown",
                },
                {"name": "checksum", "source": "checksum/parsed", "default": "unknown"},
                {
                    "name": "exec",
                    "source": "exec/parsed",
                    "type": "bool",
                    "default": False,
                },
                {"name": "sync", "source": "sync/parsed", "default": "unknown"},
                {
                    "name": "compression",
                    "source": "compression/parsed",
                    "default": "unknown",
                },
                {
                    "name": "compressratio",
                    "source": "compressratio/parsed",
                    "default": "unknown",
                },
                {"name": "quota", "source": "quota/parsed", "default": "unknown"},
                {"name": "copies", "source": "copies/parsed", "default": 0},
                {
                    "name": "readonly",
                    "source": "readonly/parsed",
                    "type": "bool",
                    "default": False,
                },
                {"name": "recordsize", "source": "recordsize/parsed", "default": 0},
                {
                    "name": "encryption_algorithm",
                    "source": "encryption_algorithm/parsed",
                    "default": "unknown",
                },
                {"name": "used", "source": "used/parsed", "default": 0},
                {"name": "available", "source": "available/parsed", "default": 0},
            ],
        )

    # ---------------------------
    #   get_disk
    # ---------------------------
    def get_disk(self) -> None:
        """Get disks from TrueNAS."""
        source = self._fetch("disk", "disk.query", "identifier")
        if source is None:
            return

        self.ds["disk"] = parse_api(
            data=self.ds["disk"],
            source=source,
            key="identifier",
            vals=[
                {"name": "name", "default": "unknown"},
                {"name": "devname", "default": "unknown"},
                {"name": "serial", "default": "unknown"},
                {"name": "size", "default": "unknown"},
                {"name": "hddstandby", "default": "unknown"},
                {"name": "hddstandby_force", "type": "bool", "default": False},
                {"name": "advpowermgmt", "default": "unknown"},
                {"name": "acousticlevel", "default": "unknown"},
                {"name": "togglesmart", "type": "bool", "default": False},
                {"name": "model", "default": "unknown"},
                {"name": "rotationrate", "default": "unknown"},
                {"name": "type", "default": "unknown"},
                {"name": "zfs_guid", "default": "unknown"},
                {"name": "identifier", "default": "unknown"},
            ],
            ensure_vals=[
                {"name": "temperature", "default": 0},
            ],
        )

        temps = self.api.query(
            "disk.temperatures",
            params={},
        )

        if temps:
            for uid, vals in self.ds["disk"].items():
                if vals["name"] in temps:
                    self.ds["disk"][uid]["temperature"] = temps[vals["name"]]

    # ---------------------------
    #   get_vm
    # ---------------------------
    def get_vm(self) -> None:
        """Get VMs from TrueNAS."""
        source = self._fetch("vm", "vm.query", "id")
        if source is None:
            return

        self.ds["vm"] = parse_api(
            data=self.ds["vm"],
            source=source,
            key="id",
            vals=[
                {"name": "id", "default": 0},
                {"name": "name", "default": "unknown"},
                {"name": "vcpus", "default": 0},
                {"name": "memory", "default": 0},
                {"name": "autostart", "type": "bool", "default": False},
                {"name": "description", "default": "unknown"},
                {
                    "name": "status",
                    "source": "status/state",
                    "default": "unknown",
                },
            ],
            ensure_vals=[
                {"name": "running", "type": "bool", "default": False},
                {"name": "cpu", "default": 0},
                {"name": "image", "default": "unknown"},
                {"name": "type", "default": "unknown"},
            ],
        )

        for uid, vals in self.ds["vm"].items():
            # Set running state first to ensure it's always updated
            status = vals.get("status", "")
            self.ds["vm"][uid]["running"] = (
                isinstance(status, str) and status.upper() == "RUNNING"
            )
            self.ds["vm"][uid]["cpu"] = vals.get("vcpus", 0)
            # Safely convert memory from MB to GB
            mem = vals.get("memory")
            if isinstance(mem, (int, float)) and mem > 0:
                self.ds["vm"][uid]["memory"] = round(mem / 1024)
            else:
                self.ds["vm"][uid]["memory"] = 0

    # ---------------------------
    #   get_cloudsync
    # ---------------------------
    def get_cloudsync(self) -> None:
        """Get cloudsync from TrueNAS."""
        source = self._fetch("cloudsync", "cloudsync.query", "id")
        if source is None:
            return

        self.ds["cloudsync"] = parse_api(
            data=self.ds["cloudsync"],
            source=source,
            key="id",
            vals=[
                {"name": "id", "default": "unknown"},
                {"name": "description", "default": "unknown"},
                {"name": "direction", "default": "unknown"},
                {"name": "path", "default": "unknown"},
                {"name": "enabled", "type": "bool", "default": False},
                {"name": "transfer_mode", "default": "unknown"},
                {"name": "snapshot", "type": "bool", "default": False},
                {"name": "state", "source": "job/state", "default": "unknown"},
                {
                    "name": "time_started",
                    "source": "job/time_started/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {
                    "name": "time_finished",
                    "source": "job/time_finished/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {"name": "job_percent", "source": "job/progress/percent", "default": 0},
                {
                    "name": "job_description",
                    "source": "job/progress/description",
                    "default": "unknown",
                },
            ],
        )

    # ---------------------------
    #   get_rsynctask
    # ---------------------------
    def get_rsynctask(self) -> None:
        """Get rsync tasks from TrueNAS."""
        source = self._fetch("rsynctask", "rsynctask.query", "id")
        if source is None:
            return

        self.ds["rsynctask"] = parse_api(
            data=self.ds["rsynctask"],
            source=source,
            key="id",
            vals=[
                {"name": "id", "default": 0},
                {"name": "description", "source": "desc", "default": "unknown"},
                {"name": "direction", "default": "unknown"},
                {"name": "path", "default": "unknown"},
                {"name": "remotehost", "default": "unknown"},
                {"name": "remoteport", "default": 0},
                {"name": "mode", "default": "unknown"},
                {"name": "remotepath", "default": "unknown"},
                {"name": "enabled", "type": "bool", "default": False},
                {"name": "state", "source": "job/state", "default": "unknown"},
                {
                    "name": "time_started",
                    "source": "job/time_started/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {
                    "name": "time_finished",
                    "source": "job/time_finished/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {"name": "job_id", "source": "job/id", "default": 0},
                {"name": "job_percent", "source": "job/progress/percent", "default": 0},
                {
                    "name": "job_description",
                    "source": "job/progress/description",
                    "default": "unknown",
                },
            ],
            ensure_vals=[
                {"name": "name", "default": "unknown"},
            ],
        )

        for uid, vals in self.ds["rsynctask"].items():
            desc = vals.get("description", "")
            path = vals.get("path", "")
            if desc and desc != "unknown":
                self.ds["rsynctask"][uid]["name"] = desc
            else:
                self.ds["rsynctask"][uid]["name"] = path if path and path != "unknown" else "unknown"

    # ---------------------------
    #   get_replication
    # ---------------------------
    def get_replication(self) -> None:
        """Get replication from TrueNAS."""
        source = self._fetch("replication", "replication.query", "id")
        if source is None:
            return

        self.ds["replication"] = parse_api(
            data=self.ds["replication"],
            source=source,
            key="id",
            vals=[
                {"name": "id", "default": 0},
                {"name": "name", "default": "unknown"},
                {"name": "source_datasets", "default": "unknown"},
                {"name": "target_dataset", "default": "unknown"},
                {"name": "recursive", "type": "bool", "default": False},
                {"name": "enabled", "type": "bool", "default": False},
                {"name": "direction", "default": "unknown"},
                {"name": "transport", "default": "unknown"},
                {"name": "auto", "type": "bool", "default": False},
                {"name": "retention_policy", "default": "unknown"},
                {"name": "state", "source": "job/state", "default": "unknown"},
                {
                    "name": "time_started",
                    "source": "job/time_started/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {
                    "name": "time_finished",
                    "source": "job/time_finished/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
                {"name": "job_percent", "source": "job/progress/percent", "default": 0},
                {
                    "name": "job_description",
                    "source": "job/progress/description",
                    "default": "unknown",
                },
            ],
        )

    # ---------------------------
    #   get_snapshottask
    # ---------------------------
    def get_snapshottask(self) -> None:
        """Get snapshot tasks from TrueNAS."""
        source = self._fetch("snapshottask", "pool.snapshottask.query", "id")
        if source is None:
            return

        self.ds["snapshottask"] = parse_api(
            data=self.ds["snapshottask"],
            source=source,
            key="id",
            vals=[
                {"name": "id", "default": 0},
                {"name": "dataset", "default": "unknown"},
                {"name": "recursive", "type": "bool", "default": False},
                {"name": "lifetime_value", "default": 0},
                {"name": "lifetime_unit", "default": "unknown"},
                {"name": "enabled", "type": "bool", "default": False},
                {"name": "naming_schema", "default": "unknown"},
                {"name": "allow_empty", "type": "bool", "default": False},
                {"name": "vmware_sync", "type": "bool", "default": False},
                {"name": "state", "source": "state/state", "default": "unknown"},
                {
                    "name": "datetime",
                    "source": "state/datetime/$date",
                    "default": 0,
                    "convert": "utc_from_timestamp",
                },
            ],
        )

    # ---------------------------
    #   get_app
    # ---------------------------
    def get_app(self) -> None:
        """Get Apps from TrueNAS."""
        source = self._fetch("app", "app.query", "id")
        if source is None:
            return

        self.ds["app"] = parse_api(
            data=self.ds["app"],
            source=source,
            key="id",
            vals=[
                {"name": "id", "default": 0},
                {"name": "name", "default": "unknown"},
                {"name": "human_version", "default": "unknown"},
                {"name": "version", "default": "unknown"},
                {"name": "latest_version", "default": "unknown"},
                {"name": "custom_app", "type": "bool", "default": False},
                {
                    "name": "update_available",
                    "source": "upgrade_available",
                    "type": "bool",
                    "default": False,
                },
                {
                    "name": "image_updates_available",
                    "type": "bool",
                    "default": False,
                },
                {
                    "name": "portal",
                    "source": "portals/Web UI",
                    "default": "unknown",
                },
                {"name": "state", "default": "unknown"},
                {"name": "icon", "source": "metadata/icon", "default": ""},
            ],
            ensure_vals=[
                {"name": "running", "type": "bool", "default": False},
            ],
        )

        for raw in source:
            if app := self.ds["app"].get(raw.get("id")):
                app["details"] = app_details(raw)

        for uid, vals in self.ds["app"].items():
            self.ds["app"][uid]["running"] = vals["state"] == "RUNNING"
            if not vals["update_available"]:
                vals.pop("update_jobid", None)
