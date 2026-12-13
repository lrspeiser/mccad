"""Optional loopback-only transport. No interactive pages."""

import hmac
import json
import os
import re

import uvicorn
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request as HTTPRequest
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from .api import Build, Request, build, catalog, explore, outputs
from .assembly_edit import AssemblyEdit, AssemblyRevision, edit, read_revision
from .imports import AssemblyReview, review
from .inspection import Inspect, inspect
from .packages import Artifact, artifact, materialize
from .revisions import (
    Conflict,
    Materialize,
    Missing,
    Read,
    Sweep,
    Write,
    commit,
    explore_enclosure,
    model_schema,
    read,
)
from .stock import parts_catalog
from .synthesis import Synthesize, synthesize
from .travel import Travel, analyze

COMMANDS = {
    "/v2/assembly": (AssemblyReview, review),
    "/v2/assembly/edit": (AssemblyEdit, edit),
    "/v2/assembly/revision": (AssemblyRevision, read_revision),
    "/v2/inspect": (Inspect, inspect),
    "/v2/motion": (Travel, analyze),
    "/v2/synthesize": (Synthesize, synthesize),
    "/v1/screen": (Request, explore),
    "/v1/build": (Build, build),
    "/v2/revisions": (Write, commit),
    "/v2/read": (Read, read),
    "/v2/sweep": (Sweep, explore_enclosure),
    "/v2/build": (Materialize, materialize),
    "/v2/artifact": (Artifact, artifact),
}


async def dispatch(req: HTTPRequest):
    token = os.getenv("MCCAD_TOKEN")
    if not token or not hmac.compare_digest(
        req.headers.get("authorization", "").encode(), ("Bearer " + token).encode()
    ):
        return JSONResponse({"error": "unauthorized"}, 401)
    if req.method in ("GET", "HEAD"):
        if req.url.path == "/v2/catalog":
            return JSONResponse(parts_catalog())
        if req.url.path == "/v2/model":
            return JSONResponse(model_schema())
        if req.url.path == "/v1/catalog":
            return JSONResponse(catalog())
        run, name = req.path_params["run"], req.path_params["name"]
        if re.fullmatch("[0-9a-f]{32}", run) and re.fullmatch("[a-z][a-z0-9_.]+", name):
            root = outputs() / run
            manifest = root / "manifest.json"
            if manifest.is_file() and (
                name == "manifest.json" or name in json.loads(manifest.read_text())["sha256"]
            ):
                return FileResponse(root / name, filename=name)
        return JSONResponse({"error": "unknown artifact"}, 404)
    raw = bytearray()
    async for chunk in req.stream():
        if len(raw) + len(chunk) > 65536:
            return JSONResponse({"error": "request too large"}, 413)
        raw.extend(chunk)
    cls, action = COMMANDS[req.url.path]
    try:
        result = await run_in_threadpool(action, cls.model_validate_json(raw))
    except ValidationError as e:
        return JSONResponse({"error": e.errors(include_input=False, include_context=False)}, 422)
    except Conflict as e:
        return JSONResponse({"error": str(e)}, 409)
    except Missing as e:
        return JSONResponse({"error": str(e)}, 404)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, 422)
    except (RuntimeError, ImportError, ArithmeticError) as e:
        return JSONResponse({"error": str(e)}, 503)
    return JSONResponse(result)


app = Starlette(
    routes=[
        Route("/v2/catalog", dispatch, methods=["GET"]),
        Route("/v2/model", dispatch, methods=["GET"]),
        Route("/v1/catalog", dispatch, methods=["GET"]),
        *(Route(path, dispatch, methods=["POST"]) for path in COMMANDS),
        Route("/v1/artifacts/{run}/{name}", dispatch, methods=["GET"]),
    ]
)


if __name__ == "__main__":
    if not os.getenv("MCCAD_TOKEN"):
        raise SystemExit("Set MCCAD_TOKEN for this session")
    uvicorn.run(app, host="127.0.0.1", port=8765, limit_concurrency=4)
