"""Repair flows: act on or ignore a problem, and remove orphaned entities."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from .actions import run_action
from .const import DOMAIN
from .problem_repairs import actions_for
from .problems import find_problems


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


class ProblemRepairFlow(RepairsFlow):
    """Offer what can be done about one problem, or ignore it."""

    def __init__(self, data: dict) -> None:
        """Initialize the flow."""
        self.entry_id = data["entry_id"]
        self.key = data["key"]
        self._placeholders = {
            name: data[name] for name in ("instance", "summary", "message")
        }

    @property
    def _coordinator(self):
        return self.hass.data.get(DOMAIN, {}).get(self.entry_id)

    async def async_step_init(self, user_input=None) -> FlowResult:
        """Show the choices."""
        coordinator = self._coordinator
        if coordinator is None:
            return self.async_abort(reason="not_loaded")
        # Already sorted out, so finishing clears the repair
        if self.key not in find_problems(coordinator):
            return self.async_create_entry(data={})

        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
        ignored = issue is not None and issue.dismissed_version is not None
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                *actions_for(coordinator, self.key),
                "unignore" if ignored else "ignore",
            ],
            description_placeholders=self._placeholders,
        )

    async def async_step_ignore(self, user_input=None) -> FlowResult:
        """Hide the repair; aborting keeps it."""
        ir.async_ignore_issue(self.hass, DOMAIN, self.issue_id, True)
        return self.async_abort(reason="ignored")

    async def async_step_unignore(self, user_input=None) -> FlowResult:
        """Show the repair again."""
        ir.async_ignore_issue(self.hass, DOMAIN, self.issue_id, False)
        return self.async_abort(reason="unignored")

    async def async_step_start(self, user_input=None) -> FlowResult:
        """Start the app or service."""
        return await self._async_run("start")

    async def async_step_restart(self, user_input=None) -> FlowResult:
        """Redeploy the app."""
        return await self._async_run("restart")

    async def async_step_run_task(self, user_input=None) -> FlowResult:
        """Run the failed task again."""
        return await self._async_run("run_task")

    async def async_step_scrub(self, user_input=None) -> FlowResult:
        """Scrub the pool."""
        return await self._async_run("scrub")

    async def async_step_dismiss(self, user_input=None) -> FlowResult:
        """Dismiss the alert on TrueNAS."""
        return await self._async_run("dismiss")

    async def _async_run(self, step: str) -> FlowResult:
        coordinator = self._coordinator
        if coordinator is None:
            return self.async_abort(reason="not_loaded")

        try:
            if not (action := actions_for(coordinator, self.key).get(step)):
                raise HomeAssistantError("That is no longer possible on TrueNAS")
            await self.hass.async_add_executor_job(run_action, coordinator, *action)
        except HomeAssistantError as err:
            return self.async_abort(
                reason="action_failed", description_placeholders={"error": str(err)}
            )

        # If it did not help, the repair comes back after the next checks
        coordinator.repairs.forget(self.key)
        await coordinator.async_refresh()
        return self.async_create_entry(data={})


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict | None
) -> RepairsFlow:
    """Create the fix flow."""
    if "key" in data:
        return ProblemRepairFlow(data)
    return OrphanedEntitiesRepairFlow(data["entry_id"])
