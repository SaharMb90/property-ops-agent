import json

import pytest
from fastapi.testclient import TestClient

from agent import tools
from agent.access import USERS, AccessDenied
from agent.loop import MAX_STEPS, ask, ungrounded
from agent.tools import Store, run_tool, tool_schemas
from pipeline.build import build

EXEC, MANAGER, ANALYST = (USERS[k] for k in ("demo-executive", "demo-manager-halifax", "demo-analyst"))


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    db = tmp_path_factory.mktemp("data") / "w.duckdb"
    return db, build(db)


@pytest.fixture
def store(built, tmp_path):
    return Store(built[0], tmp_path / "audit.jsonl")


class Script:
    """Plays back fixed model turns, including turns a well-behaved model would not take."""
    name = "script"

    def __init__(self, *turns):
        self.turns = list(turns)

    def step(self, user, messages, tools):
        return self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]


def call(name, **args):
    return [{"type": "tool_use", "id": "x", "name": name, "input": args}]


def text(t):
    return [{"type": "text", "text": t}]


# pipeline
def test_defects_are_rejected_with_reasons(built):
    got = {(s, r): n for s, r, n in built[1]["rejects"]}
    assert got == {("leases", "duplicate"): 6, ("leases", "unknown_property"): 1, ("payments", "duplicate"): 15,
                   ("payments", "bad_type"): 1, ("payments", "non_positive_amount"): 1, ("payments", "unknown_lease"): 1}


# access control
def test_manager_sees_only_own_properties(store):
    r = run_tool(store, MANAGER, "portfolio_kpis", {})
    assert {p["property_id"] for p in r["properties"]} == {"P03", "P05"}
    with pytest.raises(AccessDenied):
        run_tool(store, MANAGER, "arrears", {"property_id": "P01"})


def test_personal_data_is_masked_for_analyst(store):
    assert "@example.com" not in json.dumps(run_tool(store, ANALYST, "arrears", {"limit": 50}))
    assert "@example.com" in json.dumps(run_tool(store, MANAGER, "arrears", {}))


def test_model_only_sees_permitted_tools():
    assert "arrears" not in {t["name"] for t in tool_schemas(EXEC)}


def test_reminder_does_not_leak_other_leases(store):
    other = run_tool(store, ANALYST, "arrears", {"property_id": "P01"})["leases"][0]["lease_id"]
    with pytest.raises(AccessDenied) as real:
        run_tool(store, MANAGER, "draft_reminder", {"lease_id": other})
    with pytest.raises(AccessDenied) as fake:
        run_tool(store, MANAGER, "draft_reminder", {"lease_id": "L7777"})
    assert str(real.value).replace(other, "") == str(fake.value).replace("L7777", "")


def test_every_call_is_audited(store):
    run_tool(store, EXEC, "portfolio_kpis", {})
    with pytest.raises(AccessDenied):
        run_tool(store, EXEC, "arrears", {})
    assert [json.loads(x)["outcome"] for x in store.audit_path.read_text().splitlines()] == ["ok", "denied"]


# agent loop
def test_forbidden_tool_call_from_model_is_blocked(store):
    r = ask(store, EXEC, Script(call("arrears"), text("Access denied.")), "arrears?")
    assert r["trace"][0]["outcome"] == "denied"


def test_injection_in_arguments_is_rejected(store):
    r = ask(store, ANALYST, Script(call("arrears", property_id="P01' OR 1=1"), text("Invalid.")), "x")
    assert r["trace"][0]["outcome"] == "invalid"


def test_invented_figure_is_withheld(store):
    r = ask(store, EXEC, Script(call("portfolio_kpis"), text("Occupancy is 99.9%.")), "occupancy?")
    assert r["untraced_figures"] == [99.9]
    assert r["status"] == "ungrounded" and "99.9" not in r["answer"]


def test_grounding_accepts_rounding():
    assert ungrounded("about 1,235 or 1234.6", "", ['{"x": 1234.56}']) == []
    assert ungrounded("1300", "", ['{"x": 1234.56}']) == [1300]


def test_numbered_list_is_not_an_invented_figure():
    assert ungrounded("1. Maple Court: 95.5%\n2. Riverside Hall: 90%", "", ['{"a": 95.5, "b": 90}']) == []
    assert ungrounded("1. Maple Court: 12%", "", ['{"a": 95.5}']) == [12]


@pytest.mark.parametrize("blank", ["", "null", "None"])
def test_blank_optional_argument_means_omitted(store, blank):
    assert run_tool(store, ANALYST, "arrears", {"property_id": blank}) == run_tool(store, ANALYST, "arrears", {})
    # it must not widen access or make a required argument optional
    seen = run_tool(store, MANAGER, "portfolio_kpis", {"property_id": blank})["properties"]
    assert {p["property_id"] for p in seen} == {"P03", "P05"}
    with pytest.raises(ValueError):
        run_tool(store, MANAGER, "draft_reminder", {"lease_id": blank})


def test_property_can_be_a_name_a_list_or_a_list_as_text(store):
    one = run_tool(store, ANALYST, "arrears", {"property_id": "P05", "limit": None})
    assert run_tool(store, ANALYST, "arrears", {"property_id": "Harbour Storage"}) == one
    both = run_tool(store, ANALYST, "portfolio_kpis", {"property_id": ["P01", "P05"]})
    assert run_tool(store, ANALYST, "portfolio_kpis", {"property_id": "['P01', 'P05']"}) == both
    assert [p["property_id"] for p in both["properties"]] == ["P01", "P05"]


@pytest.mark.parametrize("sneaky", [["P03", "P01"], "['P03', 'P01']", "Maple Court", ["P03", "Maple Court"]])
def test_flexible_property_never_widens_access(store, sneaky):
    with pytest.raises(AccessDenied):
        run_tool(store, MANAGER, "arrears", {"property_id": sneaky})


def test_row_limit_is_capped(store):
    assert len(run_tool(store, ANALYST, "arrears", {"limit": 1000})["leases"]) <= 50


def test_prompt_names_what_the_role_cannot_do():
    from agent.llm import system_prompt
    assert "arrears (" in system_prompt(EXEC) and "arrears (" not in system_prompt(MANAGER)


def test_loop_is_bounded(store):
    r = ask(store, EXEC, Script(call("portfolio_kpis")), "loop")
    assert r["status"] == "step_limit" and len(r["trace"]) == MAX_STEPS


def test_openai_compatible_round_trip(store, monkeypatch):
    from agent import llm
    sent, replies = [], [
        {"content": None, "tool_calls": [{"id": "c1", "function": {"name": "portfolio_kpis", "arguments": "{}"}}]},
        {"content": "Done."}]

    class Reply:
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": replies[len(sent) - 1]}]}

    monkeypatch.setattr(llm.httpx, "post", lambda url, **k: sent.append(k["json"]) or Reply())
    r = ask(store, EXEC, llm.OpenAICompatiblePlanner("http://x/v1", "m"), "kpis?")
    assert r["answer"] == "Done." and r["trace"][0]["outcome"] == "ok"
    assert [m["role"] for m in sent[1]["messages"]] == ["system", "user", "assistant", "tool"]


# API
@pytest.fixture
def client(store, monkeypatch):
    from agent import api
    from agent.llm import RulePlanner
    monkeypatch.setattr(api, "store", store)
    monkeypatch.setattr(api, "planner", RulePlanner())
    tools.APPROVALS.clear()
    return TestClient(api.app)


def auth(t):
    return {"Authorization": f"Bearer {t}"}


def test_api_requires_token(client):
    assert client.get("/api/kpis").status_code == 401


def test_reminder_needs_human_approval(client, store):
    lease = run_tool(store, MANAGER, "arrears", {})["leases"][0]["lease_id"]
    m = auth("demo-manager-halifax")
    r = client.post("/api/chat", json={"question": f"Draft a reminder for {lease}"}, headers=m).json()
    assert "Nothing was sent" in r["answer"]
    item = client.get("/api/approvals", headers=m).json()[0]
    assert item["status"] == "pending"
    url = f"/api/approvals/{item['id']}"
    assert client.post(url, json={"decision": "approved"}, headers=auth("demo-analyst")).status_code == 404
    assert client.post(url, json={"decision": "approved"}, headers=m).json()["status"] == "approved"
    assert client.post(url, json={"decision": "rejected"}, headers=m).status_code == 409
