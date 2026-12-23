"""A Home Assistant instance talking to a fake TrueNAS."""

import copy

import pytest

from custom_components.truenas.api import TrueNASAPI

DATA = {
    "system.info": {"version": "25.10.7", "hostname": "bender", "uptime_seconds": 1000, "physmem": 1000,
                    "system_product": "x", "system_manufacturer": "y"},
    "interface.query": [{"id": "eth0", "name": "eth0", "state": {}}],
    "service.query": [{"id": 1, "service": "cifs", "enable": True, "state": "RUNNING"}],
    "disk.query": [{"identifier": "{serial}A", "name": "sda", "size": 10, "serial": "S1"}],
    "disk.temperatures": {"sda": 30},
    "pool.dataset.query": [{"id": "tank/a", "name": "tank/a", "mountpoint": "/mnt/tank/a",
                            "used": {"parsed": 5}, "available": {"parsed": 5}}],
    "pool.query": [{"guid": "g1", "id": 1, "name": "tank", "path": "/mnt/tank/a", "status": "ONLINE", "healthy": True,
                    "topology": {"data": [{"children": [{"disk": "sda", "status": "ONLINE", "children": [],
                                 "stats": {"read_errors": 0, "write_errors": 0, "checksum_errors": 0}}]}]}}],
    "boot.get_state": {"name": "boot-pool", "status": "ONLINE", "healthy": True, "free": 5, "allocated": 5, "path": "/"},
    "vm.query": [{"id": 1, "name": "haos", "status": {"state": "RUNNING"}, "vcpus": 2, "memory": 4096}],
    "cloudsync.query": [],
    "rsynctask.query": [{"id": 3, "desc": "backup", "job": {"state": "RUNNING", "id": 77}}],
    "replication.query": [],
    "pool.snapshottask.query": [],
    "app.query": [{"id": "mealie", "name": "mealie", "state": "RUNNING", "human_version": "1", "version": "1",
                   "latest_version": "1", "upgrade_available": False,
                   "metadata": {"icon": "https://example.test/mealie.png"}}],
    "alert.list": [{"uuid": "u1", "level": "CRITICAL", "formatted": "boot-pool degraded", "dismissed": False}],
    "update.status": {"code": "NORMAL", "status": {}},
    "reporting.netdata_get_data": [],
    "sharing.smb.query": [{"id": 1, "name": "media", "path": "/mnt/tank/media", "enabled": True}],
    "sharing.nfs.query": [{"id": 1, "path": "/mnt/tank/backup", "ro": True}],
    "app.rollback_versions": ["0.9"],
    "app.rollback": None,
    "sharing.smb.update": {"id": 1},
    "cronjob.query": [{"id": 5, "description": "Proton backup", "enabled": True, "command": "rclone sync secret",
                       "schedule": {"minute": "0", "hour": "2", "dom": "*", "month": "*", "dow": "2"}}],
    "core.get_jobs": [{"id": 9, "arguments": [5, True], "state": "SUCCESS",
                       "time_finished": {"$date": 1798000000000}}],
    "cronjob.run": None,
}


class FakeNAS:
    def __init__(self):
        self.data = copy.deepcopy(DATA)
        self.calls = []
        self.responses = {}
        self.failing = set()
        self.events = {}
        self.streams = []

    def query(self, api, method, params={}):
        self.calls.append((method, params))
        api._error = ""
        if method in self.failing:
            return None
        if method in self.responses:
            return self.responses[method]
        return copy.deepcopy(self.data.get(method))

    def stream(self, api, name, **kwargs):
        self.streams.append(name)
        return copy.deepcopy(self.events.get(name.split(":", 1)[0], []))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def nas(monkeypatch):
    fake = FakeNAS()
    monkeypatch.setattr(TrueNASAPI, "connect", lambda self: True)
    monkeypatch.setattr(TrueNASAPI, "connected", lambda self: True)
    monkeypatch.setattr(TrueNASAPI, "query", lambda self, *a, **k: fake.query(self, *a, **k))
    monkeypatch.setattr(TrueNASAPI, "stream", lambda self, *a, **k: fake.stream(self, *a, **k))
    return fake
