"""Generate the local HTTP service contract. Use python -m mccad.contract."""

import json

from .api import Build, Request


def definition():
    schemas = {}
    for cls in (Request, Build):
        schema = cls.model_json_schema(ref_template="#/components/schemas/{model}")
        schemas.update(schema.pop("$defs"))
        schemas[cls.__name__] = schema
    obj = {"type": "object"}
    sha = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
    run = {"type": "string", "pattern": "^[a-f0-9]{32}$"}
    schemas["ScreenResult"] = {
        "type": "object",
        "required": ["summary", "front", "truncated"],
        "properties": {
            "summary": {
                **obj,
                "required": ["selected", "evaluated", "feasible", "front_count"],
                "properties": {
                    "selected": {"type": ["object", "null"]},
                    **{k: {"type": "integer"} for k in ("evaluated", "feasible", "front_count")},
                },
            },
            "front": {"type": "array", "maxItems": 25, "items": obj},
            "truncated": {"type": "boolean"},
        },
    }
    schemas["Manifest"] = {
        "type": "object",
        "required": ["status", "run", "candidate_id", "study_sha256", "sha256", "fea", "spice"],
        "properties": {
            "run": run,
            "candidate_id": {"type": "string"},
            "study_sha256": sha,
            "status": {"const": "exploratory"},
            "sha256": {**obj, "additionalProperties": sha},
            "fea": {"type": ["object", "null"]},
            "spice": {"type": ["object", "null"]},
        },
    }

    def media(schema):
        return {"application/json": {"schema": schema}}

    def responses(content):
        return {
            "200": {"description": "Success", "content": content},
            "401": {"description": "Invalid or missing token"},
        }

    paths = {
        "/v1/catalog": {"get": {"operationId": "catalogList", "responses": responses(media(obj))}}
    }
    paths["/v1/artifacts/{run}/{name}"] = {
        "get": {
            "operationId": "artifactRead",
            "parameters": [
                {"in": "path", "required": True, "name": "run", "schema": run},
                {"in": "path", "required": True, "name": "name", "schema": {"type": "string"}},
            ],
            "responses": {
                **responses({"*/*": {"schema": {"type": "string", "format": "binary"}}}),
                "404": {"description": "Unknown run or artifact"},
            },
        }
    }
    for name, op, req, res in (
        ("screen", "studyScreen", "Request", "ScreenResult"),
        ("build", "candidateBuild", "Build", "Manifest"),
    ):
        paths["/v1/" + name] = {
            "post": {
                "operationId": op,
                "requestBody": {
                    "required": True,
                    "content": media({"$ref": "#/components/schemas/" + req}),
                },
                "responses": {
                    **responses(media({"$ref": "#/components/schemas/" + res})),
                    "413": {"description": "Request exceeds 64 KiB"},
                    "422": {"description": "Invalid input or no eligible build"},
                    "503": {"description": "Unavailable worker or failed check"},
                },
            }
        }
    return {
        "openapi": "3.1.0",
        "info": {"title": "McCAD local study API", "version": "0.1.0"},
        "servers": [{"url": "http://127.0.0.1:8765"}],
        "security": [{"token": []}],
        "paths": paths,
        "components": {
            "securitySchemes": {"token": {"type": "http", "scheme": "bearer"}},
            "schemas": schemas,
        },
    }


if __name__ == "__main__":
    print(json.dumps(definition(), indent=2))
