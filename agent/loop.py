"""Bounded tool-use loop with a grounding check on every figure in the final answer."""
import json
import re
import time

from pydantic import ValidationError

from .access import AccessDenied, User
from .tools import Store, run_tool, tool_schemas

MAX_STEPS = 5
_NUM = re.compile(r"(?<![A-Za-z\d])\d[\d,]*(?:\.\d+)?")


_LIST_MARKER = re.compile(r"^\s*\d+[.)]\s+", re.M)


def _numbers(text: str) -> set[float]:
    return {float(m.replace(",", "")) for m in _NUM.findall(text)}


def ungrounded(answer: str, question: str, results: list[str]) -> list[float]:
    """Figures in the answer that appear in neither the tool results nor the question.

    A figure counts as grounded if it equals a source figure rounded to 0, 1 or 2 decimals.
    It is a check on numbers only; it cannot tell whether a figure is attached to the right label.
    """
    source = _numbers(question) | {n for r in results for n in _numbers(r)}
    ok = {round(s, d) for s in source for d in (0, 1, 2)} | source
    return sorted(n for n in _numbers(_LIST_MARKER.sub("", answer)) if n not in ok)


def ask(store: Store, user: User, planner, question: str) -> dict:
    messages, trace, results = [{"role": "user", "content": question}], [], []
    started = time.perf_counter()
    withheld, bad = None, []
    answer, status = "I could not finish this within the step limit.", "step_limit"
    for _ in range(MAX_STEPS):
        content = planner.step(user, messages, tool_schemas(user))
        calls = [c for c in content if c["type"] == "tool_use"]
        if not calls:
            answer = "".join(c.get("text", "") for c in content if c["type"] == "text")
            bad = ungrounded(answer, question, results)
            status = "ok"
            if bad:
                withheld = answer
                answer, status = "I withheld the answer because it contained figures I could not trace to the data.", "ungrounded"
            break
        messages.append({"role": "assistant", "content": content})
        blocks = []
        for c in calls:
            block = {"type": "tool_result", "tool_use_id": c["id"]}
            try:
                out = json.dumps(run_tool(store, user, c["name"], c["input"]), default=str)
                results.append(out)
                block["content"], outcome = out, "ok"
            except AccessDenied as e:
                block |= {"content": str(e), "is_error": True}
                outcome = "denied"
            except ValidationError as e:
                block |= {"content": "Invalid arguments. " + "; ".join(
                    f"{x['loc'][0] if x['loc'] else 'request'}: {x['msg']}" for x in e.errors()[:3]), "is_error": True}
                outcome = "invalid"
            blocks.append(block)
            trace.append({"tool": c["name"], "args": c["input"], "outcome": outcome}
                         | ({"error": block["content"]} if outcome != "ok" else {}))
        messages.append({"role": "user", "content": blocks})
    return {"answer": answer, "status": status, "planner": planner.name, "trace": trace,
            "untraced_figures": bad, "withheld": withheld,
            "ms": round((time.perf_counter() - started) * 1000)}
