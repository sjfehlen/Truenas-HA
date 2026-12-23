"""Webhook that lets TrueNAS push alerts and notices to Home Assistant.

A webhook has no login, so it only refreshes data and fires an event. It never
runs anything on TrueNAS.
"""

from __future__ import annotations

import json
import re

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.network import NoURLAvailableError

from .const import DOMAIN, EVENT_WEBHOOK

MAX_BODY = 16 * 1024
MAX_FIELD = 2000


def _clean(value) -> str:
    """Strip HTML and cap the length of a received field."""
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    return text.strip()[:MAX_FIELD]


def parse_payload(body: str) -> dict[str, str]:
    """Read a Slack-style, generic JSON or plain text body.

    TrueNAS's Slack and Mattermost alert services post {"text": ...}.
    """
    try:
        data = json.loads(body)
    except ValueError:
        data = None

    if not isinstance(data, dict):
        data = {"message": body}

    return {
        "title": _clean(data.get("title")),
        "message": _clean(data.get("message") or data.get("text")),
        "level": _clean(data.get("level")),
    }


@callback
def async_register_webhook(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Register this entry's webhook, creating its secret id once."""
    if CONF_WEBHOOK_ID not in entry.data:
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_WEBHOOK_ID: webhook.async_generate_id()},
        )

    async def handle(hass, webhook_id, request: web.Request) -> web.Response:
        if (request.content_length or 0) > MAX_BODY:
            return web.Response(status=413)

        payload = parse_payload((await request.text())[:MAX_BODY])
        hass.bus.async_fire(
            EVENT_WEBHOOK,
            {"instance": entry.data[CONF_NAME], "entry_id": entry.entry_id, **payload},
        )
        if coordinator := hass.data.get(DOMAIN, {}).get(entry.entry_id):
            await coordinator.async_request_refresh()

        return web.Response(status=200)

    webhook.async_register(
        hass,
        DOMAIN,
        f"TrueNAS {entry.data[CONF_NAME]}",
        entry.data[CONF_WEBHOOK_ID],
        handle,
        local_only=True,
        allowed_methods=["POST", "PUT"],
    )
    entry.async_on_unload(
        lambda: webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID])
    )


@callback
def async_webhook_url(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """The address TrueNAS should post to, preferring the local one."""
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if not webhook_id:
        return ""

    try:
        return webhook.async_generate_url(
            hass, webhook_id, allow_external=False, allow_ip=True
        )
    except NoURLAvailableError:
        return webhook.async_generate_path(webhook_id)
