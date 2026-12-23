"""TrueNAS sensor platform."""

from __future__ import annotations

from logging import getLogger
from datetime import date, datetime
from decimal import Decimal

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import TrueNASCoordinator
from .entity import TrueNASEntity, async_add_entities
from .sensor_types import (
    SENSOR_SERVICES,
    SENSOR_TYPES,
)
from .problems import find_problems, pending_updates

_LOGGER = getLogger(__name__)


# ---------------------------
#   async_setup_entry
# ---------------------------
async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    _async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up entry for TrueNAS component."""
    dispatcher = {
        "TrueNASSensor": TrueNASSensor,
        "TrueNASUptimeSensor": TrueNASUptimeSensor,
        "TrueNASClousyncSensor": TrueNASClousyncSensor,
        "TrueNASRsynctaskSensor": TrueNASRsynctaskSensor,
        "TrueNASDatasetSensor": TrueNASDatasetSensor,
    }
    await async_add_entities(hass, config_entry, dispatcher)
    coordinator = hass.data[DOMAIN][config_entry.entry_id]
    _async_add_entities(
        [
            TrueNASProblemsSensor(coordinator),
            TrueNASUpdatesSensor(coordinator),
            TrueNASAppsSensor(coordinator),
        ]
    )


# ---------------------------
#   Summaries, for widgets and dashboards
# ---------------------------
class TrueNASSummarySensor(CoordinatorEntity[TrueNASCoordinator], SensorEntity):
    """A count about the whole NAS."""

    _attr_has_entity_name = False
    key: str
    label: str

    def __init__(self, coordinator: TrueNASCoordinator) -> None:
        super().__init__(coordinator)
        inst = coordinator.config_entry.data[CONF_NAME]
        self._attr_unique_id = f"{inst.lower()}-summary_{self.key}"
        self._attr_name = f"{inst} {self.label}"
        self.entity_id = f"sensor.{slugify(inst)}_{self.key}"
        host = coordinator.data["system_info"]["hostname"]
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, f"{inst}_{host}")})


class TrueNASProblemsSensor(TrueNASSummarySensor):
    """Number of things that need attention."""

    key = "problems"
    label = "problems"
    _attr_icon = "mdi:alert-circle-outline"

    @property
    def native_value(self) -> int:
        return len(find_problems(self.coordinator))

    @property
    def extra_state_attributes(self) -> dict:
        return {"problems": list(find_problems(self.coordinator).values())}


class TrueNASUpdatesSensor(TrueNASSummarySensor):
    """Number of pending updates."""

    key = "updates"
    label = "updates"
    _attr_icon = "mdi:package-up"

    @property
    def native_value(self) -> int:
        return len(pending_updates(self.hass, self.coordinator))

    @property
    def extra_state_attributes(self) -> dict:
        return {"updates": pending_updates(self.hass, self.coordinator)}


class TrueNASAppsSensor(TrueNASSummarySensor):
    """Number of running apps."""

    key = "apps_running"
    label = "apps running"
    _attr_icon = "mdi:apps"

    @property
    def native_value(self) -> int:
        return sum(a["state"] == "RUNNING" for a in self.coordinator.data["app"].values())

    @property
    def extra_state_attributes(self) -> dict:
        return {"total": len(self.coordinator.data["app"])}


# ---------------------------
#   TrueNASSensor
# ---------------------------
class TrueNASSensor(TrueNASEntity, SensorEntity):
    """Define an TrueNAS sensor."""

    _platform_domain = "sensor"

    def __init__(
        self,
        coordinator: TrueNASCoordinator,
        entity_description,
        uid: str | None = None,
    ):
        super().__init__(coordinator, entity_description, uid)
        self._attr_suggested_unit_of_measurement = (
            self.entity_description.suggested_unit_of_measurement
        )

    @property
    def native_value(self) -> StateType | date | datetime | Decimal:
        """Return the value reported by the sensor."""
        return self._data[self.entity_description.data_attribute]

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit the value is expressed in."""
        if self.entity_description.native_unit_of_measurement:
            if self.entity_description.native_unit_of_measurement.startswith("data__"):
                uom = self.entity_description.native_unit_of_measurement[6:]
                if uom in self._data:
                    return self._data[uom]

            return self.entity_description.native_unit_of_measurement

        return None


# ---------------------------
#   TrueNASUptimeSensor
# ---------------------------
class TrueNASUptimeSensor(TrueNASSensor):
    """Define an TrueNAS Uptime sensor."""

    async def restart(self) -> None:
        """Restart TrueNAS systen."""
        await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "system.reboot",
            ["Home Assistant Integration"],
        )

    async def stop(self) -> None:
        """Shutdown TrueNAS systen."""
        await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "system.shutdown",
            ["Home Assistant Integration"],
        )


# ---------------------------
#   TrueNASDatasetSensor
# ---------------------------
class TrueNASDatasetSensor(TrueNASSensor):
    """Define an TrueNAS Dataset sensor."""

    async def snapshot(self) -> None:
        """Create dataset snapshot."""
        ts = datetime.now().isoformat(sep="_", timespec="microseconds")
        await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "pool.snapshot.create",
            {"dataset": f"{self._data['name']}", "name": f"custom-{ts}"},
        )


# ---------------------------
#   TrueNASClousyncSensor
# ---------------------------
class TrueNASClousyncSensor(TrueNASSensor):
    """Define an TrueNAS Cloudsync sensor."""

    async def start(self) -> None:
        """Run cloudsync job."""
        tmp_job = await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "cloudsync.get_instance",
            [self._data["id"]],
        )

        if "job" not in tmp_job:
            _LOGGER.error(
                "Clousync job %s (%s) invalid",
                self._data["description"],
                self._data["id"],
            )
            return
        if "state" in tmp_job["job"] and tmp_job["job"]["state"] in [
            "WAITING",
            "RUNNING",
        ]:
            _LOGGER.warning(
                "Clousync job %s (%s) is already running",
                self._data["description"],
                self._data["id"],
            )
            return

        await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "cloudsync.sync",
            [self._data["id"]],
        )

    async def stop(self) -> None:
        """Abort cloudsync job."""
        tmp_job = await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "cloudsync.get_instance",
            [self._data["id"]],
        )

        if "job" not in tmp_job:
            _LOGGER.error(
                "Clousync job %s (%s) invalid",
                self._data["description"],
                self._data["id"],
            )
            return
        if "state" in tmp_job["job"] and tmp_job["job"]["state"] not in [
            "WAITING",
            "RUNNING",
        ]:
            _LOGGER.warning(
                "Clousync job %s (%s) is not running",
                self._data["description"],
                self._data["id"],
            )
            return

        await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "cloudsync.abort",
            [self._data["id"]],
        )


# ---------------------------
#   TrueNASRsynctaskSensor
# ---------------------------
class TrueNASRsynctaskSensor(TrueNASSensor):
    """Define a TrueNAS Rsync task sensor."""

    async def start(self) -> None:
        """Run rsync task."""
        tmp_job = await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "rsynctask.get_instance",
            [self._data["id"]],
        )

        if "job" not in tmp_job:
            _LOGGER.error(
                "Rsynctask %s (%s) invalid",
                self._data["description"],
                self._data["id"],
            )
            return
        if tmp_job["job"] and "state" in tmp_job["job"] and tmp_job["job"]["state"] in [
            "WAITING",
            "RUNNING",
        ]:
            _LOGGER.warning(
                "Rsynctask %s (%s) is already running",
                self._data["description"],
                self._data["id"],
            )
            return

        await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "rsynctask.run",
            [self._data["id"]],
        )

    async def stop(self) -> None:
        """Abort rsync task."""
        tmp_job = await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "rsynctask.get_instance",
            [self._data["id"]],
        )

        if "job" not in tmp_job:
            _LOGGER.error(
                "Rsynctask %s (%s) invalid",
                self._data["description"],
                self._data["id"],
            )
            return
        if not tmp_job["job"] or "state" not in tmp_job["job"] or tmp_job["job"]["state"] not in [
            "WAITING",
            "RUNNING",
        ]:
            _LOGGER.warning(
                "Rsynctask %s (%s) is not running",
                self._data["description"],
                self._data["id"],
            )
            return

        await self.hass.async_add_executor_job(
            self.coordinator.api.query,
            "core.job_abort",
            [tmp_job["job"]["id"]],
        )
