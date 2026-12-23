"""Which datasets the user chose to monitor."""

from __future__ import annotations

from collections.abc import Mapping

from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import CONF_DATASET_CHILDREN, CONF_DATASETS, DOMAIN
from .entity import build_unique_id
from .sensor_types import SENSOR_TYPES

DATASET = next(d for d in SENSOR_TYPES if d.key == "dataset")


def is_monitored(options: Mapping, dataset_id: str) -> bool:
    """Return True if the dataset should have an entity and be listed."""
    selected = options.get(CONF_DATASETS)
    if not selected or dataset_id in selected:
        return True

    return options.get(CONF_DATASET_CHILDREN, True) and any(
        dataset_id.startswith(f"{parent}/") for parent in selected
    )


@callback
def async_apply_selection(hass: HomeAssistant, coordinator) -> None:
    """Disable entities of datasets left out, and re-enable picked ones.

    Disabling keeps the entity id and history. Entities the user disabled
    themselves are never touched.
    """
    entry = coordinator.config_entry
    registry = er.async_get(hass)

    for item in list(coordinator.ds["dataset"].values()):
        entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN, build_unique_id(entry.data[CONF_NAME], DATASET, item)
        )
        if not entity_id:
            continue

        disabled_by = registry.async_get(entity_id).disabled_by
        if is_monitored(entry.options, item["id"]):
            if disabled_by is er.RegistryEntryDisabler.INTEGRATION:
                registry.async_update_entity(entity_id, disabled_by=None)
        elif disabled_by is None:
            registry.async_update_entity(
                entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION
            )
