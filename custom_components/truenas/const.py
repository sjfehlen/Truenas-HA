"""Constants used by the TrueNAS integration."""

import voluptuous as vol

from homeassistant.const import Platform
from homeassistant.helpers import config_validation as cv

# Fired when TrueNAS posts to the webhook
EVENT_WEBHOOK = "truenas_webhook"

# Alert levels the panel bundles by type
INFO_ALERT_LEVELS = ("INFO", "NOTICE")

# Sent after every coordinator refresh so open panels redraw
SIGNAL_UPDATED = "truenas_panel_updated"

# Refreshes (1 per minute) an item must be missing before cleanup is suggested
ORPHAN_REFRESHES = 10

PLATFORMS = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.UPDATE,
]

DOMAIN = "truenas"
DEFAULT_NAME = "root"
ATTRIBUTION = "Data provided by TrueNAS integration"

DEFAULT_HOST = "10.0.0.1"
DEFAULT_USERNAME = "admin"

DEFAULT_DEVICE_NAME = "TrueNAS"
DEFAULT_SSL_VERIFY = False

# Option: address of a Scrutiny server for SMART data
CONF_SCRUTINY_URL = "scrutiny_url"
# Option: notify services told about new problems
CONF_NOTIFY = "notify"
# Seconds TrueNAS has to be unreachable before that is worth a message
OFFLINE_DELAY = 300

# Option: where the panel shows up
CONF_PANEL = "panel"
# From least to most restrictive; with several NAS the most restrictive wins
PANEL_MODES = ("sidebar", "hidden", "off")
# Option: only admins can open the panel
CONF_ADMIN_ONLY = "admin_only"
# Options: datasets to monitor (none picked means all) and their children
CONF_DATASETS = "datasets"
CONF_DATASET_CHILDREN = "dataset_children"
# Option: services that are off on purpose and never flagged
CONF_IGNORED_SERVICES = "ignored_services"
# Option: apps that are stopped on purpose
CONF_IGNORED_APPS = "ignored_apps"
# Options: how full a pool gets before it is a problem, in percent
CONF_POOL_WARN = "pool_warn"
CONF_POOL_CRITICAL = "pool_critical"
# Option: disk temperature in Celsius that is a problem; 0 is off
CONF_DISK_TEMP = "disk_temp"
# Option: which problems are sent to phones
CONF_NOTIFY_TYPES = "notify_types"
NOTIFY_TYPES = (
    "pool",
    "disks",
    "tasks",
    "apps",
    "services",
    "alerts",
    "offline",
    "updates",
)
# Option: seconds between checks of TrueNAS
CONF_REFRESH = "refresh_interval"

DEFAULTS = {
    CONF_DATASETS: [],
    CONF_DATASET_CHILDREN: True,
    CONF_IGNORED_SERVICES: [],
    CONF_IGNORED_APPS: [],
    CONF_NOTIFY: [],
    # Updates are not a problem, so they are only sent when asked for
    CONF_NOTIFY_TYPES: [t for t in NOTIFY_TYPES if t != "updates"],
    CONF_SCRUTINY_URL: "",
    CONF_ADMIN_ONLY: True,
    CONF_PANEL: "sidebar",
    CONF_POOL_WARN: 80,
    CONF_POOL_CRITICAL: 90,
    CONF_DISK_TEMP: 0,
    CONF_REFRESH: 60,
}

TO_REDACT = {
    "webhook_id",
    "username",
    "password",
    "encryption_password",
    "encryption_salt",
    "host",
    "api_key",
    "serial",
    "system_serial",
    "ip4_addr",
    "ip6_addr",
    "account",
    "key",
    "notes",
}

SERVICE_CLOUDSYNC_RUN = "cloudsync_run"
SCHEMA_SERVICE_CLOUDSYNC_RUN = {}

SERVICE_CLOUDSYNC_ABORT = "cloudsync_abort"
SCHEMA_SERVICE_CLOUDSYNC_ABORT = {}

SERVICE_DATASET_SNAPSHOT = "dataset_snapshot"
SCHEMA_SERVICE_DATASET_SNAPSHOT = {}

SERVICE_SYSTEM_REBOOT = "system_reboot"
SCHEMA_SERVICE_SYSTEM_REBOOT = {}

SERVICE_SYSTEM_SHUTDOWN = "system_shutdown"
SCHEMA_SERVICE_SYSTEM_SHUTDOWN = {}

SERVICE_SERVICE_START = "service_start"
SCHEMA_SERVICE_SERVICE_START = {}
SERVICE_SERVICE_STOP = "service_stop"
SCHEMA_SERVICE_SERVICE_STOP = {}
SERVICE_SERVICE_RESTART = "service_restart"
SCHEMA_SERVICE_SERVICE_RESTART = {}
SERVICE_SERVICE_RELOAD = "service_reload"
SCHEMA_SERVICE_SERVICE_RELOAD = {}

SERVICE_VM_START = "vm_start"
SERVICE_VM_START_OVERCOMMIT = "overcommit"
SCHEMA_SERVICE_VM_START = {vol.Optional(SERVICE_VM_START_OVERCOMMIT): cv.boolean}
SERVICE_VM_STOP = "vm_stop"
SCHEMA_SERVICE_VM_STOP = {}

SERVICE_APP_START = "app_start"
SCHEMA_SERVICE_APP_START = {}
SERVICE_APP_STOP = "app_stop"
SCHEMA_SERVICE_APP_STOP = {}

SERVICE_RSYNCTASK_RUN = "rsynctask_run"
SCHEMA_SERVICE_RSYNCTASK_RUN = {}
SERVICE_RSYNCTASK_ABORT = "rsynctask_abort"
SCHEMA_SERVICE_RSYNCTASK_ABORT = {}
