"""REST API. Run: uvicorn agent.api:app --reload"""
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pipeline.build import DB, build
from .access import USERS, AccessDenied, User
from .llm import make_planner
from .loop import ask
from .tools import APPROVALS, Store, run_tool

if not DB.exists():
    build()
app = FastAPI(title="Property Ops Agent")
store, planner = Store(), make_planner()


def current_user(authorization: Annotated[str, Header()] = "") -> User:
    user = USERS.get(authorization.removeprefix("Bearer "))
    if not user:
        raise HTTPException(401, "Unknown token")
    return user


Me = Annotated[User, Depends(current_user)]


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class Decision(BaseModel):
    decision: Literal["approved", "rejected"]


def _tool(user: User, name: str, args: dict) -> dict:
    try:
        return run_tool(store, user, name, args)
    except AccessDenied as e:
        raise HTTPException(403, str(e))


@app.get("/api/me")
def me(user: Me):
    return {"id": user.id, "role": user.role, "properties": user.properties, "tools": sorted(user.tools),
            "planner": planner.name}


@app.get("/api/kpis")
def kpis(user: Me):
    return _tool(user, "portfolio_kpis", {})


@app.get("/api/properties/{property_id}/occupancy")
def occupancy(property_id: Literal["P01", "P02", "P03", "P04", "P05"], user: Me):
    return _tool(user, "occupancy_trend", {"property_id": property_id})


@app.post("/api/chat")
def chat(body: Question, user: Me):
    try:
        result = ask(store, user, planner, body.question)
        result.pop("withheld")  # for the evaluation report only; never send it to the browser
        return result
    except httpx.HTTPError:
        raise HTTPException(502, "The language model is unavailable")


def _may_approve(user: User, item: dict) -> bool:
    return "draft_reminder" in user.tools and item["property_id"] in user.properties


@app.get("/api/approvals")
def approvals(user: Me):
    return [a for a in APPROVALS.values() if _may_approve(user, a)]


@app.post("/api/approvals/{approval_id}")
def decide(approval_id: str, body: Decision, user: Me):
    item = APPROVALS.get(approval_id)
    if not item or not _may_approve(user, item):
        raise HTTPException(404, "Not found")
    if item["status"] != "pending":
        raise HTTPException(409, "Already decided")
    item |= {"status": body.decision, "decided_by": user.id}
    store.audit(user, "approval", {"id": approval_id}, body.decision)
    return item  # this demo has no mail integration: approving sends nothing


dist = Path(__file__).resolve().parent.parent / "web" / "dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True))
