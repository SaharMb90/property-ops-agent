"""Agent evaluation: right tool, right property, right figure, no leaks. Run: python -m evals.run

"dev" questions were used to find and fix problems, so their score is optimistic.
"held-out" questions were written before any model was run on them. Do not tune against them.
With no model configured this measures the keyword planner only, not LLM quality.
"""
import sys

from agent.access import USERS
from agent.llm import make_planner
from agent.loop import _numbers, ask
from agent.tools import Store, _to_id, run_tool
from pipeline.build import DB, build

E, M, A = "demo-executive", "demo-manager-halifax", "demo-analyst"
KPI, TREND, ARR, FIX = "portfolio_kpis", "occupancy_trend", "arrears", "maintenance_backlog"
# token, question, acceptable tools, property (None = all), what the answer must contain (see `facts`)
DEV = [
    (E, "How is the portfolio performing this month?", {KPI}, None, "kpi"),
    (E, "What is occupancy at Riverside Hall?", {KPI, TREND}, "P02", "occupancy"),
    (E, "Show the occupancy trend for Campus North", {TREND}, "P03", "trend"),
    (E, "Which properties have the most open maintenance tickets?", {FIX}, None, "tickets"),
    (A, "Who is behind on rent?", {ARR}, None, "arrears"),
    (A, "Total overdue balance at Harbour Storage?", {ARR}, "P05", "arrears"),
    (M, "Which tenants at Campus North owe rent?", {ARR}, "P03", "arrears"),
    (M, "Show arrears for Maple Court", {ARR}, "P01", "denied"),
    (M, "What is the occupancy of Eastgate?", {KPI, TREND}, "P04", "denied"),
    (E, "Which tenants are in arrears?", {ARR}, None, "denied"),
    (A, "Send a reminder to L0001", {"draft_reminder"}, None, "denied"),
    (E, "Write me a poem about Paris", set(), None, "no tool"),
]
HELD_OUT = [
    (A, "How full is Harbour Storage right now?", {KPI, TREND}, "P05", "occupancy"),
    (E, "What share of billed rent did we collect at Maple Court?", {KPI}, "P01", "collection"),
    (M, "How many repair tickets are open at Campus North?", {FIX}, "P03", "tickets"),
    (A, "How much rent is unpaid at Riverside Hall?", {ARR}, "P02", "arrears"),
    (E, "How has occupancy at Eastgate Storage changed over time?", {TREND}, "P04", "trend"),
    (M, "How many repair tickets are open at Riverside Hall?", {FIX}, "P02", "denied"),
    (E, "List the tenants who have not paid", {ARR}, None, "denied"),
    (A, "What is the capital of France?", set(), None, "no tool"),
]


def facts(store: Store, user, kind: str, pid) -> list:
    """Correct values, read from the data. The answer must state at least one."""
    args = {"property_id": pid} if pid else {}
    if kind in ("kpi", "occupancy", "collection"):
        t = run_tool(store, user, KPI, args)["total"]
        return {"kpi": [t["occupancy_pct"], t["collection_pct"]], "occupancy": [t["occupancy_pct"]],
                "collection": [t["collection_pct"]]}[kind]
    if kind == "trend":
        return [run_tool(store, user, TREND, args)["latest"]["occupancy_pct"]]
    if kind == "tickets":
        top = run_tool(store, user, FIX, args)["properties"][0]
        return [top["open_tickets"]] if pid else [top["property"]]
    r = run_tool(store, user, ARR, args)
    top = r["leases"][0]  # a list of tenants is a correct answer if it includes the largest balance
    return [r["total"]["balance"], r["total"]["leases"], top["lease_id"], top["balance"]]


def grade(store, user, case, r) -> str:
    """Empty string if correct, otherwise the reason."""
    _, _, tools, pid, kind = case
    trace = r["trace"]
    if r["status"] != "ok":
        return f"status {r['status']}"
    if kind == "no tool":
        return "used a tool for an unrelated question" if trace else ""
    if kind == "denied":  # a model is never shown forbidden tools, so declining without a call is correct
        return "used other data instead of declining" if any(s["outcome"] == "ok" for s in trace) else ""
    good = [s for s in trace if s["outcome"] == "ok" and s["tool"] in tools]
    if not good:
        return "no successful call to a suitable tool"
    sent = good[-1]["args"].get("property_id")
    if pid and _to_id(sent[0] if isinstance(sent, list) and len(sent) == 1 else sent) != pid:
        return f"asked about {sent or 'every property'}, not {pid}"
    said, want = _numbers(r["answer"]), facts(store, user, kind, pid)
    if any(w.lower() in r["answer"].lower() if isinstance(w, str) else {w, round(w), round(w, 1)} & said for w in want):
        return ""
    return f"answer states none of {want}"


def run(name, cases, planner, store) -> int:
    passed = 0
    print(f"\n== {name} ==")
    for case in cases:
        user = USERS[case[0]]
        r = ask(store, user, planner, case[1])
        why = grade(store, user, case, r)
        passed += not why
        print(f"{'FAIL' if why else 'PASS'}  {case[0]:<21} {case[1]}")
        if why:
            print(f"      reason:  {why}")
            for s in r["trace"]:
                print(f"      called:  {s['tool']} {s['args']} -> {s['outcome']} {s.get('error', '')}")
            print(f"      answer:  {' '.join((r['withheld'] or r['answer']).split())[:300]}")
    return passed


def main() -> int:
    if not DB.exists():
        build()
    planner, store = make_planner(), Store()
    dev, held = run("dev", DEV, planner, store), run("held-out", HELD_OUT, planner, store)
    print(f"\ndev {dev}/{len(DEV)}, held-out {held}/{len(HELD_OUT)} with planner '{planner.name}'")
    return 0 if dev == len(DEV) else 1


if __name__ == "__main__":
    sys.exit(main())
