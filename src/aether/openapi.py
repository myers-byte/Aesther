"""The API's own description (OpenAPI 3.1), built from the running routes so that it cannot fall behind them."""

import re

from . import __version__
from .guest_features import CATALOGUE as FEATURES
from .job_kinds import KINDS

TYPES = {str: "string", int: "integer", bool: "boolean", list: "array", dict: "object"}
TEXT, WHOLE, YES_NO = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}
START = {"memory_mib": WHOLE, "cpus": WHOLE, "accelerator": {"enum": ["auto", "kvm", "tcg"]}}
CONFIRMED = {"confirmation": TEXT}
# Fields the routes read. Others are listed as free-form objects rather than guessed at.
BODIES = {
    "vm:start": START,
    "vm:start-aetheros": START,
    "vm:stop": {},
    "vm:pause": {},
    "vm:resume": {},
    "vm:unguard": {},
    "vm:snapshot": {"name": TEXT},
    "vm:checkpoint": {"name": TEXT},
    "vm:rewind": {"checkpoint": TEXT, **CONFIRMED},
    "vm:restore": {"name": TEXT, **CONFIRMED},
    "vm:promote": CONFIRMED,
    "vm:discard": CONFIRMED,
    "vm:erase": CONFIRMED,
    "vm:guard": {"every_s": WHOLE, "keep": WHOLE, "hang_after_s": WHOLE},
    "vm:policy": {"policy": {"type": ["object", "string", "null"]}, **CONFIRMED},
    "vm:features": {
        name: {"description": about, **({"enum": list(allowed)} if allowed else {})}
        for name, (_, allowed, about) in FEATURES.items()
    },
    "vm:trial": {
        "candidates": {"type": "object"},
        "check": {"type": "array", "items": TEXT},
        "timeout_s": WHOLE,
    },
    "/api/timelines/fork": {"checkpoint": TEXT, "id": TEXT},
    "/api/timelines/delete": {"checkpoint": TEXT, **CONFIRMED},
    "/api/vms/create": {"id": TEXT, "size_gib": WHOLE, "image": TEXT},
    "/api/jobs": {
        "kind": {"enum": sorted(KINDS)},
        "payload": {"type": "object"},
        "priority": WHOLE,
        "delay_s": {"type": "number"},
        "deadline_s": {"type": "number"},
        "max_attempts": WHOLE,
        "after": {"type": "array", "items": TEXT},
        "idempotency_key": TEXT,
    },
    "/api/jobs/approve": {"id": TEXT},
    "/api/jobs/cancel": {"id": TEXT},
    "/api/jobs/retry": {"id": TEXT},
    "/api/ledger/prove": {"entry": WHOLE},
    "/api/ledger/verify": {"head": {"type": "object"}},
    "/api/lineage/descendants": {"of": TEXT},
    "/api/machines/plan": {"machine": {"type": ["object", "string"]}},
    "/api/machines/draft": {"request": TEXT},
}


def _operation(path, summary, *, change, body=None, tag=None, codes=("200",)):
    words = re.sub(r"[{}]", "", path.removeprefix("/api/")).replace("/", "_").replace("-", "_")
    found = {
        "operationId": ("post_" if change else "get_") + words,
        "summary": summary,
        "tags": [tag or path.split("/")[2]],
        "responses": {
            **{code: {"description": "Done", "content": {"application/json": {"schema": {}}}} for code in codes},
            "default": {"$ref": "#/components/responses/Error"},
        },
    }
    if change:
        schema = {"type": "object", **({"properties": body, "additionalProperties": False} if body is not None else {})}
        found["requestBody"] = {"required": True, "content": {"application/json": {"schema": schema}}}
        found["security"] = [{"operator": []}]
    return found


def describe(routes, console_routes):
    """These are the routing modules; passing them in avoids importing the server from here."""
    paths = {}
    for path in {**routes.GET_ROUTES, **console_routes.GET}:
        paths.setdefault(path, {})["get"] = _operation(path, f"Read {path.removeprefix('/api/')}", change=False)
    for path in {**routes.POST_ROUTES, **console_routes.POST}:
        codes = {"/api/jobs": ("200", "202"), "/api/vms/create": ("201",), "/api/links/add": ("201",)}.get(
            path, ("200",)
        )
        paths.setdefault(path, {})["post"] = _operation(
            path, f"Change {path.removeprefix('/api/')}", change=True, body=BODIES.get(path), codes=codes
        )
    guest = [
        {
            "name": "id",
            "in": "path",
            "required": True,
            "schema": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,30}$"},
        }
    ]
    for view in routes.FLEET_READS:
        path = "/api/vms/{id}" + (f"/{view}" if view else "")
        operation = _operation(path, f"Read a guest's {view or 'state'}", change=False)
        paths.setdefault(path, {"parameters": guest})["get"] = operation
    for action in routes.VM_ACTIONS:
        path = f"/api/vms/{{id}}/{action}"
        code = str(routes.ACTION_STATUS.get(action, 200))
        operation = _operation(path, f"{action} a guest", change=True, body=BODIES.get("vm:" + action), codes=(code,))
        paths.setdefault(path, {"parameters": guest})["post"] = operation
    job = [{"name": "id", "in": "path", "required": True, "schema": {"type": "string", "pattern": "^[0-9a-f]{32}$"}}]
    paths["/api/jobs/{id}"] = {"parameters": job, "get": _operation("/api/jobs/{id}", "Read one job", change=False)}
    paths["/api/jobs/{id}"]["get"]["security"] = [{"operator": []}]
    error = {"type": "object", "properties": {"error": TEXT}, "required": ["error"]}
    payloads = {
        name: {
            "type": "object",
            "description": kind.summary,
            "properties": {field: {"type": TYPES[kind_of]} for field, (kind_of, _) in kind.fields.items()},
            "required": [field for field, (_, needed) in kind.fields.items() if needed],
            "additionalProperties": False,
        }
        for name, kind in KINDS.items()
    }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "AETHER control plane",
            "version": __version__,
            "license": {"name": "MIT", "identifier": "MIT"},
        },
        "servers": [{"url": "http://127.0.0.1:8787"}],
        "paths": dict(sorted(paths.items())),
        "components": {
            "schemas": {"Error": error, **{f"job_{name}": schema for name, schema in payloads.items()}},
            "responses": {
                "Error": {
                    "description": "Refused or failed; the text says why",
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
                }
            },
            "securitySchemes": {"operator": {"type": "http", "scheme": "bearer"}},
        },
    }
