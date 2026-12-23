"""The event stream, against a local stand-in for TrueNAS."""

import json
import threading

import pytest
from websockets.sync.server import serve

from custom_components.truenas.api import TrueNASAPI


@pytest.fixture
def server(socket_enabled):
    reply = {}

    def handle(socket):
        auth = json.loads(socket.recv())
        socket.send(json.dumps({"id": auth["id"], "result": auth["params"] == ["key"]}))
        subscribe = json.loads(socket.recv())
        socket.send(json.dumps({"id": subscribe["id"], "result": "ident"}))
        for message in reply["messages"]:
            socket.send(json.dumps(message))
        for _ in socket:
            pass

    with serve(handle, "127.0.0.1", 0) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        reply["url"] = f"http://127.0.0.1:{srv.socket.getsockname()[1]}"
        yield reply
        srv.shutdown()


def update(fields):
    return {"method": "collection_update", "params": {"msg": "added", "fields": fields}}


def test_collects_until_limit_or_quiet(server):
    server["messages"] = [update({"data": str(n)}) for n in range(3)]
    api = TrueNASAPI(server["url"], "key", False)
    assert api.stream("x:{}", limit=10, idle=0.2, timeout=3) == [{"data": "0"}, {"data": "1"}, {"data": "2"}]
    assert api.stream("x:{}", limit=2, idle=0.2, timeout=3) == [{"data": "0"}, {"data": "1"}]


def test_reports_refusals(server):
    server["messages"] = [{"method": "notify_unsubscribed", "params": {"error": {"reason": "App is stopped"}}}]
    with pytest.raises(RuntimeError, match="App is stopped"):
        TrueNASAPI(server["url"], "key", False).stream("x:{}", limit=1, timeout=3)
    with pytest.raises(RuntimeError, match="API key"):
        TrueNASAPI(server["url"], "wrong", False).stream("x:{}", limit=1, timeout=3)
