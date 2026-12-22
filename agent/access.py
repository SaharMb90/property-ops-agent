"""Who may see and do what. Enforced in the tool layer, never in the prompt."""
from dataclasses import dataclass

ALL = ("P01", "P02", "P03", "P04", "P05")


@dataclass(frozen=True)
class User:
    id: str
    role: str
    properties: tuple[str, ...]
    can_see_pii: bool
    tools: frozenset[str]


READ = {"portfolio_kpis", "occupancy_trend", "maintenance_backlog"}
USERS = {
    # demo tokens; replace with real identity (e.g. OIDC) before any real use
    "demo-executive": User("exec", "executive", ALL, False, frozenset(READ)),
    "demo-manager-halifax": User("manager.halifax", "property_manager", ("P03", "P05"), True,
                                 frozenset(READ | {"arrears", "draft_reminder"})),
    "demo-analyst": User("analyst", "analyst", ALL, False, frozenset(READ | {"arrears"})),
}


class AccessDenied(Exception):
    pass
