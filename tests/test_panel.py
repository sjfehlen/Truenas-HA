"""Panel feed, live entity rebuild, cleanup, actions and webhook."""

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events, async_mock_service

from homeassistant.components.repairs import DOMAIN as REPAIRS
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.truenas.actions import run_action
from custom_components.truenas.const import DOMAIN, ORPHAN_REFRESHES
from custom_components.truenas.problem_repairs import actions_for
from custom_components.truenas.problems import find_problems


async def setup(hass):
    await async_setup_component(hass, "http", {})
    await async_setup_component(hass, REPAIRS, {})
    entry = MockConfigEntry(
        domain=DOMAIN, data={"name": "TrueNAS", "host": "nas", "api_key": "k", "verify_ssl": False}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, hass.data[DOMAIN][entry.entry_id]


async def refresh(hass, coordinator, times=1):
    for _ in range(times):
        await coordinator.async_refresh()
        await hass.async_block_till_done()


async def test_entities_appear_and_disappear(hass, nas):
    _, coordinator = await setup(hass)
    assert hass.states.get("binary_sensor.truenas_apps_mealie").state == "on"

    nas.data["app.query"].append({**nas.data["app.query"][0], "id": "new", "name": "new"})
    await refresh(hass, coordinator, 2)
    assert hass.states.get("binary_sensor.truenas_apps_new").state == "on"
    assert hass.states.get("update.truenas_apps_new")

    nas.data["app.query"].pop()
    await refresh(hass, coordinator)
    assert hass.states.get("binary_sensor.truenas_apps_new").state == "unavailable"

    nas.data["app.query"].append({**nas.data["app.query"][0], "id": "new", "name": "new"})
    await refresh(hass, coordinator)
    assert hass.states.get("binary_sensor.truenas_apps_new").state == "on"


async def test_cleanup_repair_removes_only_missing(hass, nas, hass_client):
    entry, coordinator = await setup(hass)
    nas.data["pool.dataset.query"] = []

    # A failed query must never mark things as deleted
    nas.failing = {"app.query"}
    await refresh(hass, coordinator, ORPHAN_REFRESHES)
    assert coordinator.orphans.confirmed == ["sensor.truenas_datasets_tank_a"]
    issue_id = f"orphaned_entities_{entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id)

    client = await hass_client()
    flow = await (await client.post("/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": issue_id})).json()
    assert "sensor.truenas_datasets_tank_a" in flow["description_placeholders"]["entities"]
    done = await (await client.post(f"/api/repairs/issues/fix/{flow['flow_id']}", json={})).json()
    assert done["type"] == "create_entry"

    registry = er.async_get(hass)
    assert registry.async_get("sensor.truenas_datasets_tank_a") is None
    assert registry.async_get("binary_sensor.truenas_apps_mealie")
    assert not ir.async_get(hass).async_get_issue(DOMAIN, issue_id)


async def test_feed_and_actions(hass, nas, hass_ws_client):
    entry, _ = await setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "truenas/subscribe"})
    assert (await client.receive_json())["success"]
    inst = (await client.receive_json())["event"]["instances"][0]
    assert inst["app"][0]["name"] == "mealie"
    assert inst["app"][0]["icon"] == "https://example.test/mealie.png"
    assert inst["dataset"][0]["used_entity"] == "sensor.truenas_datasets_tank_a"
    assert inst["pool"][0]["free_entity"]
    assert inst["entities"]["cpu"] == "sensor.truenas_system_cpu_usage"
    assert inst["alert"][0]["message"] == "boot-pool degraded"
    assert "/api/webhook/" in inst["webhook_url"]

    async def act(msg_id, kind, action, uid=None):
        msg = {"id": msg_id, "type": "truenas/action", "entry_id": entry.entry_id, "kind": kind, "action": action}
        if uid:
            msg["uid"] = uid
        await client.send_json(msg)
        while True:
            reply = await client.receive_json()
            if reply["type"] == "result":
                return reply

    assert (await act(2, "app", "restart", "mealie"))["success"]
    assert ("app.redeploy", ["mealie"]) in nas.calls
    assert (await act(3, "rsynctask", "abort", "3"))["success"]
    assert ("core.job_abort", [77]) in nas.calls
    assert (await act(4, "service", "stop", "1"))["success"]
    assert ("service.control", ["STOP", "cifs"]) in nas.calls
    assert not (await act(5, "app", "stop", "nope"))["success"]
    assert not (await act(6, "app", "delete", "mealie"))["success"]

    nas.responses["vm.stop"] = {"jsonrpc": "2.0", "error": {"message": "x", "data": {"reason": "VM busy"}}}
    reply = await act(7, "vm", "stop", "1")
    assert reply["error"]["message"] == "VM busy"


async def test_actions_need_admin(hass, nas, hass_ws_client, hass_read_only_access_token):
    await setup(hass)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json({"id": 1, "type": "truenas/subscribe"})
    assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_webhook(hass, nas, hass_client_no_auth):
    entry, _ = await setup(hass)
    events = async_capture_events(hass, "truenas_webhook")
    client = await hass_client_no_auth()
    url = f"/api/webhook/{entry.data['webhook_id']}"
    before = len(nas.calls)

    assert (await client.post(url, json={"text": "<b>Disk</b> failed"})).status == 200
    assert (await client.post(url, data="plain notice")).status == 200
    assert (await client.post(url, data="x" * 20000)).status == 413
    await hass.async_block_till_done()

    assert [e.data["message"] for e in events] == ["Disk  failed", "plain notice"]
    assert len(nas.calls) > before


async def test_unload(hass, nas):
    entry, _ = await setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_admin_only_setting(hass, nas, hass_ws_client, hass_read_only_access_token):
    entry, _ = await setup(hass)
    panel = lambda: hass.data["frontend_panels"][DOMAIN]
    assert panel().require_admin

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {"admin_only": False})
    await hass.async_block_till_done()
    assert not panel().require_admin

    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json({"id": 1, "type": "truenas/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"]["instances"][0]["webhook_url"] == ""

    base = {"type": "truenas/action", "entry_id": entry.entry_id}
    await client.send_json({"id": 2, **base, "kind": "app", "action": "stop", "uid": "mealie"})
    assert (await client.receive_json())["success"]
    await client.send_json({"id": 3, **base, "kind": "system", "action": "reboot"})
    while (reply := await client.receive_json())["type"] != "result":
        pass
    assert reply["error"]["code"] == "unauthorized"
    assert not any(method == "system.reboot" for method, _ in nas.calls)


async def test_dismiss_alerts(hass, nas, hass_ws_client):
    def alert(uuid, klass, level):
        return {"uuid": uuid, "klass": klass, "level": level, "formatted": uuid, "dismissed": False}

    nas.data["alert.list"] = [
        alert("a", "ScrubFinished", "INFO"),
        alert("b", "ScrubFinished", "INFO"),
        alert("c", "ScrubFinished", "CRITICAL"),
        alert("d", "Other", "INFO"),
    ]
    entry, _ = await setup(hass)
    client = await hass_ws_client(hass)

    async def act(msg_id, kind, uid):
        await client.send_json({"id": msg_id, "type": "truenas/action", "entry_id": entry.entry_id,
                                "kind": kind, "action": "dismiss", "uid": uid})
        return await client.receive_json()

    assert (await act(1, "alert_group", "ScrubFinished"))["success"]
    assert [p for m, p in nas.calls if m == "alert.dismiss"] == [["a"], ["b"]]
    assert (await act(2, "alert", "c"))["success"]
    assert ("alert.dismiss", ["c"]) in nas.calls


async def test_dataset_selection(hass, nas, hass_ws_client):
    def dataset(name):
        return {"id": name, "name": name, "mountpoint": f"/mnt/{name}", "used": {"parsed": 5}, "available": {"parsed": 5}}

    nas.data["pool.dataset.query"] = [dataset("tank/a"), dataset("tank/a/child"), dataset("tank/b")]
    entry, _ = await setup(hass)
    registry = er.async_get(hass)
    prefix = "sensor.truenas_datasets_tank_"

    async def configure(user_input):
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        await hass.config_entries.options.async_configure(flow["flow_id"], user_input)
        await hass.async_block_till_done()
        return hass.data[DOMAIN][entry.entry_id]

    def disabled():
        return {n for n in ("a", "a_child", "b") if registry.async_get(prefix + n).disabled}

    coordinator = await configure({"datasets": ["tank/a"]})
    assert disabled() == {"b"}
    await refresh(hass, coordinator, ORPHAN_REFRESHES)
    assert coordinator.orphans.confirmed == []
    assert coordinator.ds["pool"]["g1"]["total"] == 10  # pools still see every dataset

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "truenas/subscribe"})
    await client.receive_json()
    names = [d["name"] for d in (await client.receive_json())["event"]["instances"][0]["dataset"]]
    assert names == ["tank/a", "tank/a/child"]

    await configure({"datasets": ["tank/a"], "dataset_children": False})
    assert disabled() == {"a_child", "b"}

    await configure({})
    assert disabled() == set()
    assert hass.states.get(prefix + "b").state != "unavailable"


async def test_ignored_services_and_image_update(hass, nas, hass_ws_client):
    entry, _ = await setup(hass)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {"ignored_services": ["cifs"]})
    await hass.async_block_till_done()

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "truenas/subscribe"})
    await client.receive_json()
    assert (await client.receive_json())["event"]["instances"][0]["service"][0]["ignored"]

    await client.send_json({"id": 2, "type": "truenas/action", "entry_id": entry.entry_id,
                            "kind": "app", "action": "pull", "uid": "mealie"})
    while (await client.receive_json())["type"] != "result":
        pass
    assert ("app.pull_images", ["mealie", {"redeploy": True}]) in nas.calls


async def test_skipped_system_update(hass, nas, hass_ws_client):
    nas.data["update.status"] = {"code": "NORMAL", "status": {"new_version": {"version": "99.0"}}}
    await setup(hass)
    client = await hass_ws_client(hass)

    async def system(msg_id):
        await client.send_json({"id": msg_id, "type": "truenas/subscribe"})
        await client.receive_json()
        return (await client.receive_json())["event"]["instances"][0]["system"]

    before = await system(1)
    assert before["update_available"] and not before["update_skipped"]

    entity = next(s.entity_id for s in hass.states.async_all("update") if s.attributes.get("latest_version") == "99.0")
    await hass.services.async_call("update", "skip", {"entity_id": entity}, blocking=True)
    assert (await system(2))["update_skipped"]


async def test_rollback_and_shares(hass, nas, hass_ws_client):
    entry, _ = await setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "truenas/subscribe"})
    await client.receive_json()
    shares = (await client.receive_json())["event"]["instances"][0]["share"]
    assert {(s["kind"], s["name"], s["readonly"]) for s in shares} == {("SMB", "media", False), ("NFS", "backup", True)}

    async def call(msg):
        await client.send_json(msg)
        while (reply := await client.receive_json())["type"] != "result":
            pass
        return reply

    base = {"entry_id": entry.entry_id, "uid": "mealie"}
    reply = await call({"id": 2, "type": "truenas/rollback_versions", **base})
    assert reply["result"]["versions"] == ["0.9"]
    action = {"type": "truenas/action", "kind": "app", "action": "rollback", **base}
    assert not (await call({"id": 3, **action}))["success"]
    assert (await call({"id": 4, "version": "0.9", **action}))["success"]
    assert ("app.rollback", ["mealie", {"app_version": "0.9", "rollback_snapshot": False}]) in nas.calls


async def test_notifications_and_summary_sensors(hass, nas):
    sent = []

    async def record(call):
        sent.append((call.data["message"], call.data["data"]["tag"].rsplit("_", 1)[-1]))

    hass.services.async_register("notify", "mobile_app_phone", record)
    entry, coordinator = await setup(hass)
    assert hass.states.get("sensor.truenas_problems").state == "1"
    assert hass.states.get("sensor.truenas_apps_running").state == "1"

    hass.config_entries.async_update_entry(entry, options={"notify": ["mobile_app_phone"]})
    await refresh(hass, coordinator, 3)
    assert sent == [("boot-pool degraded", "alert:u1")]

    nas.data["alert.list"] = []
    await refresh(hass, coordinator, 2)
    assert sent[1:] == [("clear_notification", "alert:u1")]
    assert hass.states.get("sensor.truenas_problems").state == "0"


async def test_cron_jobs(hass, nas, hass_ws_client):
    nas.data["core.get_jobs"][0]["state"] = "FAILED"
    entry, _ = await setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "truenas/subscribe"})
    await client.receive_json()
    (job,) = (await client.receive_json())["event"]["instances"][0]["cronjob"]
    assert (job["name"], job["state"], job["schedule"]) == ("Proton backup", "FAILED", "0 2 * * 2")
    assert "command" not in job
    assert "Cron job failed: Proton backup" in hass.states.get("sensor.truenas_problems").attributes["problems"]

    await client.send_json({"id": 2, "type": "truenas/action", "entry_id": entry.entry_id,
                            "kind": "cronjob", "action": "run", "uid": "5"})
    while (await client.receive_json())["type"] != "result":
        pass
    assert ("cronjob.run", [5, True]) in nas.calls


async def test_disk_health(hass, nas, hass_ws_client, aioclient_mock):
    device = {"serial_number": "S1", "device_status": 0}
    aioclient_mock.get("http://scrutiny/api/summary", json={"data": {"summary": {
        "w1": {"device": device, "smart": {"power_on_hours": 100, "collector_date": "2026-12-23T00:00:00Z"}},
        "w2": {"device": {"serial_number": "gone", "device_status": 1}},
    }}})
    aioclient_mock.get("http://scrutiny/api/device/w1/details", json={"data": {"smart_results": [
        {"attrs": {"5": {"raw_value": 8}, "197": {"raw_value": 0}}}]}})
    entry, coordinator = await setup(hass)
    assert "Disk" not in str(hass.states.get("sensor.truenas_problems").attributes)

    hass.config_entries.async_update_entry(entry, options={"scrutiny_url": "http://scrutiny/"})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "truenas/subscribe"})
    await client.receive_json()
    inst = (await client.receive_json())["event"]["instances"][0]
    (disk,) = inst["disk"]
    assert disk["health"]["level"] == "warn" and disk["health"]["reasons"] == ["8 reallocated"]
    assert disk["health"]["zfs"]["pool"] == "tank" and "serial" not in disk
    assert inst["scrutiny"]["reachable"]
    assert "Disk sda: 8 reallocated" in hass.states.get("sensor.truenas_problems").attributes["problems"]

    aioclient_mock.clear_requests()
    aioclient_mock.get("http://scrutiny/api/summary", status=500)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.scrutiny._fetched = -10000
    await refresh(hass, coordinator)
    assert not coordinator.scrutiny.reachable
    assert next(iter(coordinator.ds["disk"].values()))["health"]["smart"]["reallocated"] == 8


async def test_share_toggle(hass, nas, hass_ws_client):
    entry, _ = await setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "truenas/action", "entry_id": entry.entry_id,
                            "kind": "share", "action": "disable", "uid": "SMB-1"})
    assert (await client.receive_json())["success"]
    assert ("sharing.smb.update", [1, {"enabled": False}]) in nas.calls


async def test_app_details_and_uptime(hass, nas, hass_ws_client, hass_read_only_access_token):
    workloads = {
        "container_details": [{"id": "c1", "service_name": "web", "image": "mealie:1", "state": "running"}],
        "used_ports": [{"container_port": 9000, "protocol": "tcp", "host_ports": [
            {"host_port": 30111, "host_ip": "0.0.0.0"}, {"host_port": 30111, "host_ip": "::"}]}],
        "volumes": [{"source": "/mnt/tank/a", "destination": "/data", "mode": "rw", "type": "bind"}],
        "networks": [{"Name": "ix-mealie_default"}],
    }
    app = nas.data["app.query"][0]
    app.update(active_workloads=workloads, notes="first login", config={"password": "hunter2"})
    nas.data["app.upgrade_summary"] = {"upgrade_human_version": "2", "changelog": "Fixes"}
    entry, coordinator = await setup(hass)
    entry_id = entry.entry_id

    def info():
        return coordinator.ds["app"]["mealie"]

    assert info()["details"]["ports"] == [{"host": 30111, "container": 9000, "protocol": "tcp"}]
    assert info()["details"]["volumes"][0]["destination"] == "/data"
    assert "hunter2" not in str(info())
    # Already running when first seen: the real start is unknown
    assert info()["since"] and info()["since_exact"] is False

    app["state"] = "STOPPED"
    await refresh(hass, coordinator)
    assert info()["since"] is None
    app["state"] = "RUNNING"
    await refresh(hass, coordinator)
    assert info()["since_exact"] is True
    first = coordinator.uptime._apps["mealie"]["since"] = "2999-01-01T00:00:00+00:00"
    await refresh(hass, coordinator)
    assert info()["since"] == first
    workloads["container_details"][0]["id"] = "c2"
    await refresh(hass, coordinator)
    assert info()["since"] != first

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "truenas/upgrade_summary", "entry_id": entry_id, "uid": "mealie"})
    assert (await client.receive_json())["result"] == {"version": "2", "changelog": "Fixes"}

    flow = await hass.config_entries.options.async_init(entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {"admin_only": False})
    await hass.async_block_till_done()
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    await reader.send_json({"id": 1, "type": "truenas/subscribe"})
    assert (await reader.receive_json())["success"]
    seen = (await reader.receive_json())["event"]["instances"][0]["app"][0]
    assert seen["details"]["notes"] == ""


async def command(client, msg_id, name, entry_id, **fields):
    await client.send_json({"id": msg_id, "type": f"truenas/{name}", "entry_id": entry_id, **fields})
    return await client.receive_json()


async def test_panel_settings(hass, nas, hass_ws_client, hass_read_only_access_token):
    nas.data["pool.dataset.query"][0]["used"]["parsed"] = 85
    nas.data["pool.dataset.query"][0]["available"]["parsed"] = 15
    entry, coordinator = await setup(hass)
    entry_id = entry.entry_id
    client = await hass_ws_client(hass)

    reply = await command(client, 1, "settings", entry_id)
    values = reply["result"]["values"]
    assert values["pool_warn"] == 80 and "updates" not in values["notify_types"]
    assert reply["result"]["choices"]["ignored_apps"] == ["mealie"]
    assert "pool_usage:tank" in find_problems(coordinator)

    bad = {**values, "pool_warn": 95, "pool_critical": 90}
    assert (await command(client, 2, "save_settings", entry_id, settings=bad))["error"]["code"] == "invalid"
    bad = {**values, "scrutiny_url": "file:///etc/passwd"}
    assert (await command(client, 3, "save_settings", entry_id, settings=bad))["error"]["code"] == "invalid"

    new = {**values, "pool_warn": 90, "disk_temp": 25, "refresh_interval": 120, "ignored_apps": ["mealie"]}
    assert (await command(client, 4, "save_settings", entry_id, settings=new))["success"]
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry_id]
    assert coordinator.update_interval.total_seconds() == 120
    problems = find_problems(coordinator)
    assert "pool_usage:tank" not in problems and "disk_temp:sda" in problems

    # The Configure dialog, which sends its prefilled lists back, keeps the other settings
    flow = await hass.config_entries.options.async_init(entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {"admin_only": False, "ignored_apps": ["mealie"]})
    await hass.async_block_till_done()
    assert entry.options["pool_warn"] == 90 and entry.options["ignored_apps"] == ["mealie"]

    reader = await hass_ws_client(hass, hass_read_only_access_token)
    for msg_id, (name, fields) in enumerate(
        [
            ("settings", {}),
            ("save_settings", {"settings": new}),
            ("task_error", {"kind": "cronjob", "uid": "5"}),
            ("app_logs", {"uid": "mealie", "container_id": "c1"}),
            ("delete_snapshot", {"uid": "tank/a", "snapshot": "tank/a@x"}),
        ],
        1,
    ):
        reply = await command(reader, msg_id, name, entry_id, **fields)
        assert reply["error"]["code"] == "unauthorized", name


async def test_lookups(hass, nas, hass_ws_client):
    nas.data["cronjob.query"][0]["command"] = "backup --password hunter2"
    nas.data["core.get_jobs"] = [{
        "id": 9, "arguments": [5, True], "state": "FAILED",
        "error": '[EFAULT] CronTask "backup --password hunter2 > /dev/null" exited with 1 (non-zero) exit status.',
        "logs_excerpt": "disk full\nExecuted CronTask - backup --password hunter2: disk full",
    }]
    app = nas.data["app.query"][0]
    app["active_workloads"] = {"container_details": [{"id": "c1", "service_name": "web", "state": "running"}]}
    nas.events = {
        "app.container_log_follow": [{"data": "\x1b[31mboom\x1b[0m\n"}, {"data": "bye"}],
        "app.stats": [[{"app_name": "mealie", "cpu_usage": 1.25, "memory": 1000,
                        "networks": [{"rx_bytes": 5, "tx_bytes": 7}]}]],
    }
    nas.data["pool.snapshot.query"] = [
        {"id": "tank/a@old", "properties": {"creation": {"rawvalue": "100"}, "used": {"rawvalue": "1"}}},
        {"id": "tank/a@new", "properties": {"creation": {"rawvalue": "200"}, "used": {"rawvalue": "2"}}},
    ]
    nas.data["pool.snapshot.delete"] = True
    entry, _ = await setup(hass)
    entry_id = entry.entry_id
    client = await hass_ws_client(hass)

    reply = await command(client, 1, "task_error", entry_id, kind="cronjob", uid="5")
    assert "hunter2" not in str(reply) and "exited with 1" in reply["result"]["error"]
    assert reply["result"]["log"].strip() == "disk full"

    reply = await command(client, 2, "app_logs", entry_id, uid="mealie", container_id="c1")
    assert reply["result"] == "boom\nbye"
    reply = await command(client, 3, "app_logs", entry_id, uid="mealie", container_id="other")
    assert reply["error"]["code"] == "action_failed"

    reply = await command(client, 4, "app_stats", entry_id)
    assert reply["result"]["mealie"] == {"cpu": 1.2, "memory": 1000, "rx": 5, "tx": 7}
    await command(client, 5, "app_stats", entry_id)
    assert sum(n.startswith("app.stats") for n in nas.streams) == 1

    reply = await command(client, 6, "snapshots", entry_id, uid="tank/a")
    assert [s["name"] for s in reply["result"]["snapshots"]] == ["new", "old"]
    reply = await command(client, 7, "delete_snapshot", entry_id, uid="tank/a", snapshot="tank/b@old")
    assert reply["error"]["code"] == "action_failed"
    assert (await command(client, 8, "delete_snapshot", entry_id, uid="tank/a", snapshot="tank/a@old"))["success"]
    assert [p for m, p in nas.calls if m == "pool.snapshot.delete"] == [["tank/a@old"]]


async def test_ups_and_notify_types(hass, nas, hass_ws_client):
    nas.data["service.query"].append({"id": 2, "service": "ups", "enable": True, "state": "RUNNING"})
    nas.data["reporting.netdata_get_data"] = [
        {"name": "upscharge", "aggregations": {"mean": {"charge": 87.4}}},
        {"name": "upsruntime", "aggregations": {"mean": {"runtime": 1200}}},
    ]
    nas.data["alert.list"].append({"uuid": "u2", "klass": "UPSOnBattery", "level": "CRITICAL", "formatted": "on battery"})
    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    entry, coordinator = await setup(hass)
    assert coordinator.ups["charge"] == 87 and coordinator.ups["status"] == "On battery"
    assert coordinator.ups["load"] is None

    hass.config_entries.async_update_entry(entry, options={"notify": ["mobile_app_phone"], "notify_types": ["apps"]})
    nas.data["app.query"][0]["state"] = "CRASHED"
    await refresh(hass, coordinator, 2)
    assert [c.data["message"] for c in calls] == ["App mealie crashed"]


def _problem_issues(hass, entry):
    prefix = f"problem_{entry.entry_id}_"
    return {
        issue_id.removeprefix(prefix): issue
        for (_, issue_id), issue in ir.async_get(hass).issues.items()
        if issue_id.startswith(prefix)
    }


async def _fix(client, entry, key, step):
    resp = await client.post(
        "/api/repairs/issues/fix",
        json={"handler": "truenas", "issue_id": f"problem_{entry.entry_id}_{key}"},
    )
    menu = await resp.json()
    assert menu["type"] == "menu", menu
    resp = await client.post(
        f"/api/repairs/issues/fix/{menu['flow_id']}", json={"next_step_id": step}
    )
    return menu["menu_options"], await resp.json()


async def test_problem_repairs(hass, nas, hass_client):
    nas.data["app.query"][0]["state"] = "CRASHED"
    entry, coordinator = await setup(hass)
    # One sighting is not enough
    assert not _problem_issues(hass, entry)
    await refresh(hass, coordinator)
    assert set(_problem_issues(hass, entry)) == {"alert:u1", "app:mealie"}

    client = await hass_client()
    options, result = await _fix(client, entry, "alert:u1", "ignore")
    assert options == ["dismiss", "ignore"]
    assert result["reason"] == "ignored"
    await refresh(hass, coordinator)
    assert _problem_issues(hass, entry)["alert:u1"].dismissed_version

    # Still ignored after a reload
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert _problem_issues(hass, entry)["alert:u1"].dismissed_version

    # A failed query must not clear it, or the ignore would be forgotten
    nas.failing.add("alert.list")
    await refresh(hass, coordinator)
    await refresh(hass, coordinator)
    assert "alert:u1" in _problem_issues(hass, entry)
    nas.failing.clear()

    options, result = await _fix(client, entry, "app:mealie", "start")
    assert options == ["start", "restart", "ignore"]
    assert result["type"] == "create_entry"
    assert ("app.start", ["mealie"]) in nas.calls
    assert "app:mealie" not in _problem_issues(hass, entry)
    # It did not help, so it is back after the next check
    await refresh(hass, coordinator)
    assert "app:mealie" in _problem_issues(hass, entry)

    # Cleared on TrueNAS
    nas.data["alert.list"] = []
    await refresh(hass, coordinator)
    await refresh(hass, coordinator)
    assert "alert:u1" not in _problem_issues(hass, entry)

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not _problem_issues(hass, entry)


async def test_problem_actions_reach_the_right_item(hass, nas):
    nas.data["service.query"][0]["state"] = "STOPPED"
    nas.data["rsynctask.query"][0]["job"]["state"] = "FAILED"
    nas.data["pool.query"][0]["healthy"] = False
    _, coordinator = await setup(hass)

    assert actions_for(coordinator, "service:cifs") == {"start": ("service", "start", "1")}
    assert actions_for(coordinator, "rsynctask:3") == {"run_task": ("rsynctask", "run", "3")}
    assert actions_for(coordinator, "pool:tank") == {"scrub": ("pool", "scrub", "g1")}
    assert actions_for(coordinator, "disk:sda") == {}
    for key in ("service:cifs", "rsynctask:3", "pool:tank"):
        for action in actions_for(coordinator, key).values():
            await hass.async_add_executor_job(run_action, coordinator, *action)
    methods = [method for method, _ in nas.calls]
    assert {"service.control", "rsynctask.run", "pool.scrub.run"} <= set(methods)


async def test_panel_visibility(hass, nas):
    entry, _ = await setup(hass)
    panels = lambda: hass.data["frontend_panels"]
    assert panels()[DOMAIN].sidebar_title == "TrueNAS"

    async def choose(mode):
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        await hass.config_entries.options.async_configure(flow["flow_id"], {"panel": mode})
        await hass.async_block_till_done()

    await choose("hidden")
    assert panels()[DOMAIN].sidebar_title is None
    assert panels()[DOMAIN].require_admin
    await choose("off")
    assert DOMAIN not in panels()
    await choose("sidebar")
    assert panels()[DOMAIN].sidebar_title == "TrueNAS"


async def test_options_critical_below_warning(hass, nas):
    entry, _ = await setup(hass)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"pool_warn": 90, "pool_critical": 80}
    )
    assert result["errors"] == {"base": "critical_below_warning"}
    assert "pool_warn" not in entry.options
