"""Local stdio server. Machine-readable messages only on stdout."""

from mcp.server.fastmcp import FastMCP

from .api import Build, Request, build, catalog, explore
from .packages import Artifact, artifact, materialize
from .revisions import (
    Materialize,
    Read,
    Sweep,
    Write,
    commit,
    explore_enclosure,
    model_schema,
    read,
)

server = FastMCP("mccad")


@server.tool()
def catalog_list() -> dict[str, object]:
    """Return the synthetic stock and electronics available for the carrier."""
    return catalog()


@server.tool()
def study_screen(request: Request) -> dict[str, object]:
    """Screen carrier designs. Use {"study":{}} for defaults. Shows up to 25 front members."""
    return explore(request)


@server.tool()
def candidate_build(request: Build) -> dict[str, object]:
    """Write to MCCAD_OUT/<run> or out/<run>. Omit candidate_id for lightest feasible."""
    return build(request)


@server.tool()
def design_schema() -> dict[str, object]:
    """Read the model.v1 JSON Schema for arbitrary feature and occurrence graphs."""
    return model_schema()


@server.tool()
def revision_write(request: Write) -> dict[str, object]:
    """Create or edit a project. Submit a source or typed operations, key and expected base."""
    return commit(request)


@server.tool()
def revision_read(request: Read) -> dict[str, object]:
    """Read current head or a historical revision, including its normalized source."""
    return read(request)


@server.tool()
def enclosure_sweep(request: Sweep) -> dict[str, object]:
    """Compare mass and surface temperature on a bounded grid without changing the project."""
    return explore_enclosure(request)


@server.tool()
def revision_build(request: Materialize) -> dict[str, object]:
    """Regenerate one pinned revision. Return evidence, file hashes and a signed handle."""
    return materialize(request)


@server.tool()
def artifact_read(request: Artifact) -> dict[str, object]:
    """Read a bounded base64 chunk of a signed build artifact. Follow next_offset to EOF."""
    return artifact(request)


if __name__ == "__main__":
    server.run(transport="stdio")
