"""Typed tools over the gold layer. The API, the agent and the MCP server all call `run_tool`."""
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional, Union

import duckdb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from pipeline.build import DB
from .access import AccessDenied, User

PropertyId = Literal["P01", "P02", "P03", "P04", "P05"]
PROPERTY_NAMES = {"maple court": "P01", "riverside hall": "P02", "campus north": "P03",
                  "eastgate storage": "P04", "harbour storage": "P05"}
WHICH = "Property name or id: " + ", ".join(f"{n.title()} = {i}" for n, i in PROPERTY_NAMES.items())
MAX_ROWS = 50


def _to_id(value):
    return PROPERTY_NAMES.get(value.strip().lower(), value.strip()) if isinstance(value, str) else value


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def tidy(cls, data):
        """Accept the ways small models write a valid request. Permissions are checked later, on the result."""
        if not isinstance(data, dict):
            return data
        # "", "null" and None all mean "left out"
        data = {k: v for k, v in data.items()
                if v is not None and not (isinstance(v, str) and v.strip().lower() in ("", "null", "none"))}
        pid = data.get("property_id")
        if isinstance(pid, str) and pid.strip().startswith("["):  # a list sent as text
            pid = [p.strip(" '\"") for p in pid.strip(" []").split(",")]
        if pid is not None:
            data["property_id"] = [_to_id(p) for p in pid] if isinstance(pid, list) else _to_id(pid)
        return data


OneOrMany = Union[PropertyId, list[PropertyId], None]


class KpiArgs(Args):
    property_id: OneOrMany = Field(None, description=f"{WHICH}. Omit for every property the user can see")


class TrendArgs(Args):
    property_id: PropertyId = Field(description=WHICH)


class ArrearsArgs(Args):
    property_id: OneOrMany = Field(None, description=f"{WHICH}. Omit for every property the user can see")
    min_months_behind: float = Field(1, ge=0, le=12)
    limit: int = Field(10, ge=1, description=f"Rows to list, at most {MAX_ROWS}. Totals always cover every lease")


class TicketArgs(Args):
    property_id: OneOrMany = Field(None, description=f"{WHICH}. Omit for every property the user can see")


class ReminderArgs(Args):
    lease_id: str = Field(pattern=r"^L\d{4}$")


SPECS: dict[str, tuple[type[Args], str]] = {
    "portfolio_kpis": (KpiArgs, "CURRENT occupancy, billed and collected rent (latest month), per property and in total."),
    "occupancy_trend": (TrendArgs, "HISTORY of occupancy by month for one property, Jan-Nov 2026. The current value is `latest`."),
    "arrears": (ArrearsArgs, "Leases with unpaid rent, largest balance first, plus totals."),
    "maintenance_backlog": (TicketArgs, "Open maintenance tickets per property, high priority count and oldest age."),
    "draft_reminder": (ReminderArgs, "Draft a rent reminder for one lease. It is queued for human approval, never sent."),
}

_lock = threading.Lock()
APPROVALS: dict[str, dict] = {}


class Store:
    def __init__(self, db: Path = DB, audit: Optional[Path] = None):
        self.db, self.audit_path = db, audit or db.parent / "audit.jsonl"

    def query(self, sql: str, params: list) -> list[dict]:
        con = duckdb.connect(str(self.db), read_only=True)
        try:
            cur = con.execute(sql, params)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
        finally:
            con.close()

    def audit(self, user: User, tool: str, args: dict, outcome: str) -> None:
        row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "user": user.id,
               "tool": tool, "args": args, "outcome": outcome}
        with _lock, open(self.audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")


def _scope(user: User, property_id: Union[str, list[str], None]) -> list[str]:
    if property_id is None:
        return list(user.properties)
    wanted = property_id if isinstance(property_id, list) else [property_id]
    if forbidden := [p for p in wanted if p not in user.properties]:
        raise AccessDenied(f"{user.role} has no access to {', '.join(forbidden)}")
    return wanted


def _mask(row: dict, user: User) -> dict:
    if not user.can_see_pii:
        row["tenant_name"] = row["tenant_email"] = "[hidden]"
    return row


def _kpis(s: Store, u: User, a: KpiArgs):
    rows = s.query("""SELECT property_id, property, city, units, occupied, occupancy_pct, billed, collected,
        round(100*collected/billed,1) collection_pct FROM gold.property_month
        WHERE month=(SELECT max(month) FROM gold.property_month) AND list_contains(?, property_id)
        ORDER BY property_id""", [_scope(u, a.property_id)])
    units, occ = sum(r["units"] for r in rows), sum(r["occupied"] for r in rows)
    billed, coll = sum(r["billed"] for r in rows), sum(r["collected"] for r in rows)
    return {"month": "2026-11", "properties": rows,
            "total": {"units": units, "occupied": occ, "occupancy_pct": round(100 * occ / units, 1),
                      "billed": round(billed, 2), "collected": round(coll, 2),
                      "collection_pct": round(100 * coll / billed, 1)}}


def _trend(s: Store, u: User, a: TrendArgs):
    rows = s.query("""SELECT property, strftime(month,'%Y-%m') AS month, occupancy_pct FROM gold.property_month
        WHERE list_contains(?, property_id) ORDER BY month""", [_scope(u, a.property_id)])
    return {"property": rows[0]["property"], "latest": {"month": rows[-1]["month"], "occupancy_pct": rows[-1]["occupancy_pct"]},
            "points": [{"month": r["month"], "occupancy_pct": r["occupancy_pct"]} for r in rows]}


def _arrears(s: Store, u: User, a: ArrearsArgs):
    where = "FROM gold.arrears WHERE list_contains(?, property_id) AND months_behind >= ?"
    p = [_scope(u, a.property_id), a.min_months_behind]
    total = s.query(f"SELECT count(*) leases, round(coalesce(sum(balance),0),2) balance {where}", p)[0]
    rows = s.query(f"""SELECT lease_id, property, unit, tenant_name, tenant_email, balance, months_behind
        {where} ORDER BY balance DESC, lease_id LIMIT ?""", p + [min(a.limit, MAX_ROWS)])
    return {"total": total, "leases": [_mask(r, u) for r in rows]}


def _tickets(s: Store, u: User, a: TicketArgs):
    rows = s.query("""SELECT property_id, property, count(*) open_tickets,
        count(*) FILTER (priority='high') high_priority, max(days_open) oldest_days
        FROM gold.open_tickets WHERE list_contains(?, property_id) GROUP BY ALL ORDER BY open_tickets DESC, property_id""",
                   [_scope(u, a.property_id)])
    return {"as_of": "2026-11-30", "properties": rows}


def _reminder(s: Store, u: User, a: ReminderArgs):
    rows = s.query("SELECT * FROM gold.arrears WHERE lease_id=?", [a.lease_id])
    # same message for "not found" and "not yours", so the tool does not leak which leases exist
    if not rows or rows[0]["property_id"] not in u.properties:
        raise AccessDenied(f"No lease in arrears named {a.lease_id} in your properties")
    r = rows[0]
    key = uuid.uuid4().hex[:8]
    APPROVALS[key] = {
        "id": key, "status": "pending", "created_by": u.id, "property_id": r["property_id"], "lease_id": a.lease_id,
        "to": r["tenant_email"], "subject": f"Rent balance for unit {r['unit']}",
        "body": f"Hello {r['tenant_name']},\n\nOur records show an unpaid balance of ${r['balance']:,.2f} for unit "
                f"{r['unit']}. If you have already paid, please ignore this message. Otherwise, please contact the "
                f"office so we can agree on a plan.\n\n{r['property']} office"}
    return {"approval_id": key, "status": "pending", "lease_id": a.lease_id, "balance": r["balance"]}


IMPL = {"portfolio_kpis": _kpis, "occupancy_trend": _trend, "arrears": _arrears,
        "maintenance_backlog": _tickets, "draft_reminder": _reminder}


def run_tool(store: Store, user: User, name: str, args: dict) -> dict:
    """Single entry point: permission check, argument validation, execution, audit."""
    try:
        if name not in SPECS or name not in user.tools:
            raise AccessDenied(f"{user.role} may not use {name}")
        result = IMPL[name](store, user, SPECS[name][0].model_validate(args))
    except AccessDenied:
        store.audit(user, name, args, "denied")
        raise
    except Exception:
        store.audit(user, name, args, "error")
        raise
    store.audit(user, name, args, "ok")
    return result


def tool_schemas(user: User) -> list[dict]:
    """Only the tools this user may call are ever shown to the model."""
    return [{"name": n, "description": d, "input_schema": m.model_json_schema()}
            for n, (m, d) in SPECS.items() if n in user.tools]
