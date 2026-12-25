"""Push new problems to the chosen notify services."""

from __future__ import annotations

import asyncio
from logging import getLogger

from homeassistant.components import frontend
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store

from .const import CONF_NOTIFY, CONF_NOTIFY_TYPES, DEFAULTS, DOMAIN, OFFLINE_DELAY
from .problems import find_problems, pending_updates

_LOGGER = getLogger(__name__)

# How a problem's key starts, mapped to the type the user picks
KEY_TYPES = {
    "pool": "pool",
    "pool_usage": "pool",
    "disk": "disks",
    "disk_temp": "disks",
    "cloudsync": "tasks",
    "cronjob": "tasks",
    "rsynctask": "tasks",
    "replication": "tasks",
    "snapshottask": "tasks",
    "app": "apps",
    "service": "services",
    "alert": "alerts",
    "update": "updates",
}


class ProblemNotifier:
    """Tell the user once about each problem, and clear it when it goes away.

    A problem has to be there on two refreshes in a row, so a blip stays quiet.
    """

    def __init__(self, hass: HomeAssistant, coordinator) -> None:
        """Initialize the notifier."""
        self.hass = hass
        self.coordinator = coordinator
        entry = coordinator.config_entry
        self._inst = entry.data[CONF_NAME]
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.notified")
        self._sent: set[str] = set()
        self._seen: set[str] = set()
        self._offline_timer = None
        self._lock = asyncio.Lock()

    @property
    def _targets(self) -> list[str]:
        return self.coordinator.config_entry.options.get(CONF_NOTIFY, [])

    async def async_load(self) -> None:
        """Remember what was already sent, so a restart doesn't repeat it."""
        self._sent = set((await self._store.async_load() or {}).get("sent", []))

    @property
    def _types(self) -> list[str]:
        return self.coordinator.config_entry.options.get(
            CONF_NOTIFY_TYPES, DEFAULTS[CONF_NOTIFY_TYPES]
        )

    def _wanted(self) -> dict[str, str]:
        """Problems, and updates if asked for, of the picked types."""
        found = find_problems(self.coordinator)
        for name in pending_updates(self.hass, self.coordinator):
            found[f"update:{name}"] = f"Update available for {name}"
        return {
            key: message
            for key, message in found.items()
            if KEY_TYPES.get(key.split(":", 1)[0]) in self._types
        }

    @callback
    def async_stop(self) -> None:
        """Cancel the pending offline message."""
        if self._offline_timer:
            self._offline_timer()
            self._offline_timer = None

    @callback
    def async_check(self) -> None:
        """Look at the latest refresh."""
        if not self._targets:
            return

        if not self.coordinator.last_update_success:
            if (
                "offline" in self._types
                and not self._offline_timer
                and "offline" not in self._sent
            ):
                self._offline_timer = async_call_later(
                    self.hass, OFFLINE_DELAY, self._async_offline
                )
            return

        self.async_stop()
        self.coordinator.config_entry.async_create_task(
            self.hass, self._async_update(self._wanted())
        )

    async def _async_offline(self, _now) -> None:
        self._offline_timer = None
        if await self._async_send("offline", "Home Assistant can't reach TrueNAS"):
            self._sent.add("offline")
            await self._async_save()

    async def _async_update(self, problems: dict[str, str]) -> None:
        async with self._lock:
            confirmed = [k for k in problems if k in self._seen and k not in self._sent]
            resolved = self._sent - set(problems)
            self._seen = set(problems)

            for key in confirmed:
                if await self._async_send(key, problems[key]):
                    self._sent.add(key)

            for key in resolved:
                await self._async_send(key, "clear_notification")
                self._sent.discard(key)

            if confirmed or resolved:
                await self._async_save()

    async def _async_save(self) -> None:
        await self._store.async_save({"sent": sorted(self._sent)})

    async def _async_send(self, key: str, message: str) -> bool:
        """Send to every target; True if any of them took it."""
        data = {"tag": f"{DOMAIN}_{self.coordinator.config_entry.entry_id}_{key}"}
        # No link when the panel is turned off
        if message != "clear_notification" and DOMAIN in self.hass.data.get(
            frontend.DATA_PANELS, {}
        ):
            # iOS reads url, Android clickAction
            data |= {"url": "/truenas", "clickAction": "/truenas"}

        sent = False
        for target in self._targets:
            try:
                await self.hass.services.async_call(
                    "notify",
                    target,
                    {"title": self._inst, "message": message, "data": data},
                    blocking=True,
                )
                sent = True
            except (HomeAssistantError, ValueError) as err:
                _LOGGER.warning("Could not notify %s: %s", target, err)
        return sent
