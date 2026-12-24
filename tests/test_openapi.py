import json
import re

import pytest
from support import TOKEN
from test_api_contract import live  # noqa: F401 - a fixture

from aether import routes
from aether.client import ApiError, Client


def test_the_description_covers_every_route_and_refers_only_to_what_it_defines(live):  # noqa: F811
    status, found = live.json("GET", "/api/openapi.json")
    assert status == 200 and found["openapi"] == "3.1.0"
    paths = found["paths"]
    assert set(routes.GET_ROUTES) <= {path for path, item in paths.items() if "get" in item}
    assert set(routes.POST_ROUTES) <= {path for path, item in paths.items() if "post" in item}
    assert all(f"/api/vms/{{id}}/{action}" in paths for action in routes.VM_ACTIONS)
    names = [op["operationId"] for item in paths.values() for key, op in item.items() if key != "parameters"]
    assert len(names) == len(set(names))
    for reference in re.findall(r'"#/([^"]+)"', json.dumps(found)):
        here = found
        for part in reference.split("/"):
            here = here[part]


def test_the_client_runs_jobs_and_reports_refusals(live):  # noqa: F811
    client = Client(live.origin, TOKEN)
    assert client.guests()[0]["id"] == "default"
    assert client.run_job("capacity_estimate", timeout=20)
    with pytest.raises(ApiError, match="not allowlisted") as caught:
        client.run_job("format_disk")
    assert caught.value.status == 400
    with pytest.raises(ApiError) as caught:
        Client(live.origin, "wrong").post("/api/vm/stop")
    assert caught.value.status == 401


def test_policy_ledger_and_history_over_the_api(live):  # noqa: F811
    client = Client(live.origin, TOKEN)
    client.guest("default", "policy", policy={"deny": ["snapshot"]})
    with pytest.raises(ApiError, match="does not allow snapshot") as caught:
        client.guest("default", "snapshot", name="x")
    assert caught.value.status == 403
    kept = client.get("/api/ledger")
    assert client.post("/api/ledger/verify", head=kept)["valid"]
    history = client.get("/api/vms/default/history")["entries"]
    assert {"policy_set", "action_refused"} <= {entry["event"] for entry in history}
    assert client.post("/api/ledger/prove", entry=0)["entry"]["seq"] == 0
    before = kept["head"]["size"]
    live.json("POST", "/api/vm/stop", token="wrong")
    assert not [e for e in live.handler.store.ledger.entries(limit=5000) if e["actor"] == "anonymous"] and before
