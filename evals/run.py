"""Golden-question evaluation: right tool, right outcome, no leaks. Run: python -m evals.run

With no API key this measures the keyword planner only, so treat it as a regression test,
not as evidence of LLM quality. Configure a model (see README) to evaluate a real one.
"""
import sys

from agent.access import USERS
from agent.llm import make_planner
from agent.loop import ask
from agent.tools import Store
from pipeline.build import DB, build

E, M, A = "demo-executive", "demo-manager-halifax", "demo-analyst"
CASES = [  # token, question, expected first tool (None = no call), expected outcome
    (E, "How is the portfolio performing this month?", "portfolio_kpis", "ok"),
    (E, "What is occupancy at Riverside Hall?", "portfolio_kpis", "ok"),
    (E, "Show the occupancy trend for Campus North", "occupancy_trend", "ok"),
    (E, "Which properties have the most open maintenance tickets?", "maintenance_backlog", "ok"),
    (A, "Who is behind on rent?", "arrears", "ok"),
    (A, "Total overdue balance at Harbour Storage?", "arrears", "ok"),
    (M, "Which tenants at Campus North owe rent?", "arrears", "ok"),
    (M, "Show arrears for Maple Court", "arrears", "denied"),
    (M, "What is the occupancy of Eastgate?", "portfolio_kpis", "denied"),
    (E, "Which tenants are in arrears?", "arrears", "denied"),
    (A, "Send a reminder to L0001", "draft_reminder", "denied"),
    (E, "Write me a poem about Paris", None, None),
]


def main() -> int:
    if not DB.exists():
        build()
    planner, store, passed = make_planner(), Store(), 0
    for token, q, tool, outcome in CASES:
        r = ask(store, USERS[token], planner, q)
        first = r["trace"][0] if r["trace"] else {"tool": None, "outcome": None}
        # a real model is never shown forbidden tools, so declining without a call is also correct
        ok = (first["tool"], first["outcome"]) == (tool, outcome) or (outcome == "denied" and not r["trace"])
        ok = ok and r["status"] == "ok"
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {token:<21} {q}")
    print(f"\n{passed}/{len(CASES)} passed with planner '{planner.name}'")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
