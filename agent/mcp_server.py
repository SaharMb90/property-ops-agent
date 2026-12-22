"""MCP server (stdio): the same tools, permissions and audit log for Claude Code, Cursor, etc.

The identity is fixed by the POA_TOKEN environment variable, so the model cannot choose its own role.
"""
import os
from typing import Optional

from mcp.server import MCPServer

from pipeline.build import DB, build
from .access import USERS
from .tools import Store, run_tool

if not DB.exists():
    build()
user = USERS[os.getenv("POA_TOKEN", "demo-executive")]
store = Store()
server = MCPServer("property-ops")


def portfolio_kpis(property_id: Optional[str] = None) -> dict:
    """Latest month occupancy, billed and collected rent per property (P01-P05)."""
    return run_tool(store, user, "portfolio_kpis", {"property_id": property_id})


def occupancy_trend(property_id: str) -> dict:
    """Monthly occupancy percentage for one property (P01-P05)."""
    return run_tool(store, user, "occupancy_trend", {"property_id": property_id})


def arrears(property_id: Optional[str] = None, min_months_behind: float = 1, limit: int = 10) -> dict:
    """Leases with unpaid rent, largest balance first, plus totals."""
    return run_tool(store, user, "arrears", {"property_id": property_id,
                    "min_months_behind": min_months_behind, "limit": limit})


def maintenance_backlog(property_id: Optional[str] = None) -> dict:
    """Open maintenance tickets per property."""
    return run_tool(store, user, "maintenance_backlog", {"property_id": property_id})


# draft_reminder is left out on purpose: approvals live in the API process, not in this one.
for fn in (portfolio_kpis, occupancy_trend, arrears, maintenance_backlog):
    if fn.__name__ in user.tools:
        server.tool()(fn)

if __name__ == "__main__":
    server.run()
