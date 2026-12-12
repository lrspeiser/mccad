"""Local stdio server. Machine-readable messages only on stdout."""

from mcp.server.fastmcp import FastMCP

from .api import Build, Request, build, catalog, explore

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


if __name__ == "__main__":
    server.run(transport="stdio")
