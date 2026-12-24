"""Show each problem as a repair that can be acted on or ignored."""

from __future__ import annotations

import re

from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .problems import TASKS, find_problems

# Refreshes a problem must be there, or be gone, before the repair follows
CONFIRM_REFRESHES = 2
MAX_SUMMARY = 100

CRITICAL_LEVELS = ("CRITICAL", "ALERT", "EMERGENCY")


def _prefix(entry_id: str) -> str:
    return f"problem_{entry_id}_"


def _plain(message: str) -> str:
    """TrueNAS alert text can hold HTML."""
    message = re.sub(r"<br\s*/?>", "\n", message, flags=re.IGNORECASE)
    return re.sub(r"<[^>]+>", " ", message).strip()


def _summary(message: str) -> str:
    line = (message.splitlines() or [""])[0]
    if len(line) > MAX_SUMMARY:
        return f"{line[:MAX_SUMMARY - 1].rstrip()}…"
    return line


def actions_for(coordinator, key: str) -> dict[str, tuple[str, str, str]]:
    """Return {menu step: (kind, action, uid)} for what can be done about a problem."""
    kind, _, ident = key.partition(":")
    ds = coordinator.ds

    def uid_of(path: str, field: str) -> str | None:
        return next(
            (str(k) for k, v in ds[path].items() if str(v.get(field)) == ident), None
        )

    if kind == "alert":
        steps = {"dismiss": ("alert", "dismiss", uid_of("alert", "id"))}
    elif kind == "app":
        uid = uid_of("app", "id")
        steps = {"start": ("app", "start", uid), "restart": ("app", "restart", uid)}
    elif kind == "service":
        steps = {"start": ("service", "start", uid_of("service", "service"))}
    elif kind in TASKS:
        steps = {"run_task": (kind, "run", uid_of(kind, "id"))}
    elif kind == "pool" and ident != "boot-pool":
        steps = {"scrub": ("pool", "scrub", uid_of("pool", "name"))}
    else:
        steps = {}

    return {step: action for step, action in steps.items() if action[2] is not None}


@callback
def async_delete_problem_issues(hass: HomeAssistant, entry_id: str) -> None:
    """Remove every problem repair of one TrueNAS."""
    prefix = _prefix(entry_id)
    for domain, issue_id in list(ir.async_get(hass).issues):
        if domain == DOMAIN and issue_id.startswith(prefix):
            ir.async_delete_issue(hass, DOMAIN, issue_id)


class ProblemRepairs:
    """Keep the repairs in step with the problems.

    Ignoring lasts as long as the problem does: once it is gone the repair is
    deleted, so the same thing happening again is reported again.
    """

    def __init__(self, hass: HomeAssistant, coordinator) -> None:
        """Initialize the repairs."""
        self.hass = hass
        self.coordinator = coordinator
        self._seen: dict[str, int] = {}
        self._gone: dict[str, int] = {}

    @callback
    def forget(self, key: str) -> None:
        """Make a problem that was just acted on prove itself again."""
        self._seen.pop(key, None)

    @callback
    def async_check(self) -> None:
        """Count one refresh and update the repairs."""
        if not self.coordinator.last_update_success:
            return

        entry = self.coordinator.config_entry
        registry = ir.async_get(self.hass)
        prefix = _prefix(entry.entry_id)
        problems = find_problems(self.coordinator)
        self._seen = {key: self._seen.get(key, 0) + 1 for key in problems}

        for key, message in problems.items():
            self._gone.pop(key, None)
            # A repair from before a restart comes straight back, still ignored
            if (
                self._seen[key] >= CONFIRM_REFRESHES
                or (DOMAIN, f"{prefix}{key}") in registry.issues
            ):
                self._async_raise(key, _plain(message))

        for domain, issue_id in list(registry.issues):
            if domain != DOMAIN or not issue_id.startswith(prefix):
                continue
            key = issue_id.removeprefix(prefix)
            if key in problems or not self._checked(key):
                continue
            self._gone[key] = self._gone.get(key, 0) + 1
            if self._gone[key] >= CONFIRM_REFRESHES:
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)
                del self._gone[key]

    def _checked(self, key: str) -> bool:
        """True if the latest query could have reported this problem."""
        kind = key.partition(":")[0]
        path = {"pool_usage": "pool", "disk_temp": "disk"}.get(kind, kind)
        return path in self.coordinator.loaded

    @callback
    def _async_raise(self, key: str, message: str) -> None:
        entry = self.coordinator.config_entry
        kind, _, ident = key.partition(":")
        level = (self.coordinator.ds["alert"].get(ident) or {}).get("level")
        severity = ir.IssueSeverity.WARNING
        if kind == "pool" or (kind == "alert" and level in CRITICAL_LEVELS):
            severity = ir.IssueSeverity.CRITICAL
        elif kind == "disk" or (kind == "alert" and level == "ERROR"):
            severity = ir.IssueSeverity.ERROR

        placeholders = {
            "instance": entry.data[CONF_NAME],
            "summary": _summary(message),
            "message": message,
        }
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{_prefix(entry.entry_id)}{key}",
            data={"entry_id": entry.entry_id, "key": key, **placeholders},
            is_fixable=True,
            severity=severity,
            translation_key="problem",
            translation_placeholders=placeholders,
        )
