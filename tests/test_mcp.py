import asyncio

from agent.mcp_server import server


def test_mcp_exposes_only_what_the_role_allows():
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"portfolio_kpis", "occupancy_trend", "maintenance_backlog"}  # default role: executive
