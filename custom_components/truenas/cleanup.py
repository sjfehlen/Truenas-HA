"""Find entities for things that no longer exist on TrueNAS."""

from __future__ import annotations

from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)

from .binary_sensor_types import SENSOR_TYPES as BINARY_SENSOR_TYPES
from .const import DOMAIN, ORPHAN_REFRESHES
from .entity import build_unique_id
from .sensor_types import SENSOR_TYPES
from .update_types import SENSOR_TYPES as UPDATE_TYPES

PLATFORM_TYPES = {
    "sensor": SENSOR_TYPES,
    "binary_sensor": BINARY_SENSOR_TYPES,
    "update": UPDATE_TYPES,
}


def _issue_id(entry_id: str) -> str:
    return f"orphaned_entities_{entry_id}"


@callback
def async_delete_issue(hass: HomeAssistant, entry_id: str) -> None:
    """Remove the cleanup repair."""
    ir.async_delete_issue(hass, DOMAIN, _issue_id(entry_id))


@callback
def async_find_orphans(hass: HomeAssistant, coordinator) -> list[er.RegistryEntry]:
    """Registry entries whose TrueNAS item is not in the latest data.

    Item types whose last query failed are skipped, so an API error never
    makes everything look deleted.
    """
    inst = coordinator.config_entry.data[CONF_NAME]
    expected: set[tuple[str, str]] = set()
    checked: list[tuple[str, str]] = []

    for domain, descriptions in PLATFORM_TYPES.items():
        for description in descriptions:
            path = description.data_path
            if not description.data_reference or path not in coordinator.loaded:
                continue

            checked.append((domain, f"{inst.lower()}-{description.key}-"))
            expected.update(
                (domain, build_unique_id(inst, description, item))
                for item in list(coordinator.ds[path].values())
            )

    return [
        entry
        for entry in er.async_entries_for_config_entry(
            er.async_get(hass), coordinator.config_entry.entry_id
        )
        if (entry.domain, entry.unique_id) not in expected
        and any(
            entry.domain == domain and entry.unique_id.startswith(prefix)
            for domain, prefix in checked
        )
    ]


class OrphanTracker:
    """Raise a repair for entities that stay missing."""

    def __init__(self, hass: HomeAssistant, coordinator) -> None:
        """Initialize the tracker."""
        self.hass = hass
        self.coordinator = coordinator
        self._misses: dict[str, int] = {}

    @property
    def confirmed(self) -> list[str]:
        """Entity ids missing long enough to suggest removing."""
        return sorted(
            entity_id
            for entity_id, misses in self._misses.items()
            if misses >= ORPHAN_REFRESHES
        )

    @callback
    def async_check(self) -> None:
        """Count one refresh and update the repair."""
        if not self.coordinator.last_update_success:
            return

        self._misses = {
            entry.entity_id: self._misses.get(entry.entity_id, 0) + 1
            for entry in async_find_orphans(self.hass, self.coordinator)
        }
        self._async_update_issue()

    @callback
    def async_remove_confirmed(self) -> None:
        """Remove the confirmed entities that are still missing."""
        entity_registry = er.async_get(self.hass)
        device_registry = dr.async_get(self.hass)
        confirmed = set(self.confirmed)
        devices = set()

        for entry in async_find_orphans(self.hass, self.coordinator):
            if entry.entity_id not in confirmed:
                continue
            devices.add(entry.device_id)
            entity_registry.async_remove(entry.entity_id)
            self._misses.pop(entry.entity_id, None)

        for device_id in devices - {None}:
            if not er.async_entries_for_device(
                entity_registry, device_id, include_disabled_entities=True
            ):
                device_registry.async_remove_device(device_id)

        self._async_update_issue()

    @callback
    def _async_update_issue(self) -> None:
        entry_id = self.coordinator.config_entry.entry_id
        entities = self.confirmed
        if not entities:
            async_delete_issue(self.hass, entry_id)
            return

        ir.async_create_issue(
            self.hass,
            DOMAIN,
            _issue_id(entry_id),
            data={"entry_id": entry_id},
            is_fixable=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="orphaned_entities",
            translation_placeholders={"count": str(len(entities))},
        )
