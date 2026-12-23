"""Repair flow that removes orphaned entities after confirmation."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult

from .const import DOMAIN


class OrphanedEntitiesRepairFlow(RepairsFlow):
    """List the orphaned entities and remove them on submit."""

    def __init__(self, entry_id: str) -> None:
        """Initialize the flow."""
        self.entry_id = entry_id

    async def async_step_init(self, user_input=None) -> FlowResult:
        """Start at the confirmation."""
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None) -> FlowResult:
        """Show the list, then remove."""
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.entry_id)
        if coordinator is None:
            return self.async_abort(reason="not_loaded")

        if user_input is not None:
            coordinator.orphans.async_remove_confirmed()
            return self.async_create_entry(data={})

        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders={
                "entities": "\n".join(
                    f"- `{entity_id}`" for entity_id in coordinator.orphans.confirmed
                )
            },
        )


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict | None
) -> RepairsFlow:
    """Create the fix flow."""
    return OrphanedEntitiesRepairFlow(data["entry_id"])
