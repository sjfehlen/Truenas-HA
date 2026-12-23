"""TrueNAS HA shared entity model."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from logging import getLogger
from typing import Any, Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ATTRIBUTION, CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    device_registry as dr,
    entity_platform as ep,
    entity_registry as er,
)
from homeassistant.helpers.entity import DeviceInfo, Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import (
    ATTRIBUTION,
    DOMAIN,
)
from .coordinator import TrueNASCoordinator
from .helper import format_attribute

_LOGGER = getLogger(__name__)


# ---------------------------
#   build_unique_id
# ---------------------------
def build_unique_id(inst: str, description, item: Mapping | None = None) -> str:
    """Return the unique id of a description, or of one item of it."""
    if item is None:
        return f"{inst.lower()}-{description.key}"

    reference = slugify(str(item[description.data_reference]).lower())
    return f"{inst.lower()}-{description.key}-{reference}"


# ---------------------------
#   async_add_entities
# ---------------------------
async def async_add_entities(
    hass: HomeAssistant, config_entry: ConfigEntry, dispatcher: dict[str, Callable]
):
    """Add entities, and keep adding them as TrueNAS gains new items."""
    platform = ep.async_get_current_platform()
    services = platform.platform.SENSOR_SERVICES
    descriptions = platform.platform.SENSOR_TYPES
    coordinator = hass.data[DOMAIN][config_entry.entry_id]
    lock = asyncio.Lock()

    for service in services:
        platform.async_register_entity_service(service[0], service[1], service[2])

    from .datasets import is_monitored

    async def async_update_controller() -> None:
        """Add entities that do not exist yet."""
        async with lock:
            entity_registry = er.async_get(hass)
            inst = config_entry.data[CONF_NAME]
            new = []

            for description in descriptions:
                data = coordinator.data[description.data_path]
                if not description.data_reference:
                    if data.get(description.data_attribute) is None:
                        continue
                    items = [(None, None)]
                else:
                    items = list(data.items())

                for uid, item in items:
                    if description.key == "dataset" and not is_monitored(
                        config_entry.options, item["id"]
                    ):
                        continue

                    entity_id = entity_registry.async_get_entity_id(
                        platform.domain, DOMAIN, build_unique_id(inst, description, item)
                    )
                    if entity_id:
                        entry = entity_registry.async_get(entity_id)
                        if entity_id in platform.entities or entry.disabled:
                            continue

                    new.append(
                        dispatcher[description.func](coordinator, description, uid)
                    )

            if new:
                _LOGGER.debug("Add %s entities", len(new))
                await platform.async_add_entities(new)

    await async_update_controller()

    @callback
    def _schedule_update() -> None:
        config_entry.async_create_task(hass, async_update_controller())

    config_entry.async_on_unload(coordinator.async_add_listener(_schedule_update))


# ---------------------------
#   TrueNASEntity
# ---------------------------
class TrueNASEntity(CoordinatorEntity[TrueNASCoordinator], Entity):
    """Define entity."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: TrueNASCoordinator,
        entity_description,
        uid: str | None = None,
    ):
        """Initialize entity."""
        super().__init__(coordinator)
        self.entity_description = entity_description
        self._inst = coordinator.config_entry.data[CONF_NAME]
        self._config_entry = self.coordinator.config_entry
        self._attr_extra_state_attributes = {ATTR_ATTRIBUTION: ATTRIBUTION}
        self._uid = uid
        if self._uid:
            self._data = coordinator.data[self.entity_description.data_path][self._uid]
        else:
            self._data = coordinator.data[self.entity_description.data_path]

        dev_group = self.entity_description.ha_group
        if self.entity_description.ha_group.startswith("data__"):
            dev_group = self.entity_description.ha_group[6:]
            if dev_group in self._data:
                dev_group = self._data[dev_group]

        object_id = "_".join(
            part
            for part in (
                slugify(self._inst),
                slugify(str(dev_group)),
                slugify(str(self.name)),
            )
            if part
        )
        self.entity_id = f"{self._platform_domain}.{object_id}"

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data[self.entity_description.data_path]
        if self._uid:
            data = data.get(self._uid)
        if data is not None:
            self._data = data
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        """Unavailable once TrueNAS no longer reports the item."""
        if (
            self._uid
            and self._uid not in self.coordinator.data[self.entity_description.data_path]
        ):
            return False
        return super().available

    @property
    def name(self) -> str:
        """Return the name for this entity."""
        if not self._uid:
            return f"{self.entity_description.name}"

        if self.entity_description.name:
            return f"{self._data[self.entity_description.data_name]} {self.entity_description.name}"

        return f"{self._data[self.entity_description.data_name]}"

    @property
    def unique_id(self) -> str:
        """Return a unique id for this entity."""
        return build_unique_id(
            self._inst, self.entity_description, self._data if self._uid else None
        )

    @property
    def device_info(self) -> DeviceInfo:
        """Return a description for device registry."""
        dev_connection = DOMAIN
        dev_connection_value = f"{self._inst}_{self.entity_description.ha_group}"
        dev_group = self.entity_description.ha_group
        if self.entity_description.ha_group == "System":
            dev_connection_value = (
                f"{self._inst}_{self.coordinator.data['system_info']['hostname']}"
            )

        if self.entity_description.ha_group.startswith("data__"):
            dev_group = self.entity_description.ha_group[6:]
            if dev_group in self._data:
                dev_group = self._data[dev_group]
                dev_connection_value = dev_group

        if self.entity_description.ha_connection:
            dev_connection = self.entity_description.ha_connection

        if self.entity_description.ha_connection_value:
            dev_connection_value = self.entity_description.ha_connection_value
            if dev_connection_value.startswith("data__"):
                dev_connection_value = f"{self._inst}_{dev_connection_value[6:]}"
                dev_connection_value = (
                    f"{self._inst}_{self._data[dev_connection_value]}"
                )

        if self.entity_description.ha_group == "System":
            return DeviceInfo(
                connections={(dev_connection, f"{dev_connection_value}")},
                identifiers={(dev_connection, f"{dev_connection_value}")},
                name=dev_group,
                model=f"{self.coordinator.data['system_info']['system_product']}",
                manufacturer=f"{self.coordinator.data['system_info']['system_manufacturer']}",
                sw_version=f"{self.coordinator.data['system_info']['version']}",
                configuration_url=f"http://{self.coordinator.config_entry.data[CONF_HOST]}",
            )
        else:
            system_device = dr.async_get(self.hass).async_get_device_by_identifier(
                (
                    DOMAIN,
                    f"{self._inst}_{self.coordinator.data['system_info']['hostname']}",
                ),
                self._config_entry.entry_id,
            )
            via_device = {"via_device_id": system_device.id} if system_device else {}
            return DeviceInfo(
                connections={(dev_connection, f"{dev_connection_value}")},
                name=dev_group,
                model=f"{self.coordinator.data['system_info']['system_product']}",
                manufacturer=f"{self.coordinator.data['system_info']['system_manufacturer']}",
                **via_device,
            )

    @property
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """Return the state attributes."""
        attributes = super().extra_state_attributes
        for variable in self.entity_description.data_attributes_list:
            if variable in self._data:
                attributes[format_attribute(variable)] = self._data[variable]

        return attributes

    async def start(self):
        """Run function."""
        raise NotImplementedError()

    async def stop(self):
        """Stop function."""
        raise NotImplementedError()

    async def restart(self):
        """Restart function."""
        raise NotImplementedError()

    async def reload(self):
        """Reload function."""
        raise NotImplementedError()

    async def snapshot(self):
        """Snapshot function."""
        raise NotImplementedError()
