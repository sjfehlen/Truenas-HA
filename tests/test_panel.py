"""Panel feed, live entity rebuild, cleanup, actions and webhook."""

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from homeassistant.components.repairs import DOMAIN as REPAIRS
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.truenas.const import DOMAIN, ORPHAN_REFRESHES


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
