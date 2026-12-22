# Property Ops Agent

An AI agent that answers questions about a property portfolio (student housing and self-storage), limited to what each user is allowed to see. It covers the whole path: messy source files, a tested data pipeline, a REST API, an agent with guardrails, an MCP server and a React dashboard.

All data is synthetic. Properties and tenants are fictional.

![Dashboard with the agent refusing an out-of-scope request](docs/screenshot.png)

## How it works

```
source CSVs ─> bronze ─> silver (typed, deduplicated, rejects kept) ─> gold (business tables)
                                                                          │
                                          typed tools: permissions, validation, audit log
                                             │                │                │
                                        FastAPI REST     agent loop       MCP server
                                             └── React + TypeScript ──┘   (Claude Code, Cursor)
```

| Concern | What the code does | Where |
|---|---|---|
| Data quality | 7 checks stop the build if they fail, including that arrears equal billed minus collected | `pipeline/build.py` |
| Access control | Roles limit tools and properties; tenant details are masked. Enforced in code, not in the prompt | `agent/access.py`, `agent/tools.py` |
| Invented figures | An answer containing a number that is not in the tool results is withheld | `agent/loop.py` |
| Risky actions | The agent can only draft a reminder. A person approves or rejects it, and nothing is emailed | `agent/api.py` |
| Traceability | Every tool call is logged with user, arguments and outcome | `data/audit.jsonl` |

## Run it

Needs Python 3.11+ and Node 22.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pipeline.build
cd web && npm install && npm run build && cd ..
uvicorn agent.api:app
```

Open http://127.0.0.1:8000. Without a model configured, the app uses keyword rules and says so on screen.

### Use a language model

A local model through [Ollama](https://ollama.com) (free), set before starting `uvicorn`:

```bash
export LLM_BASE_URL=http://localhost:11434/v1     # PowerShell: $env:LLM_BASE_URL="http://localhost:11434/v1"
export LLM_MODEL=qwen2.5:3b                        # PowerShell: $env:LLM_MODEL="qwen2.5:3b"
```

In Windows Command Prompt use `set LLM_BASE_URL=http://localhost:11434/v1` and `set LLM_MODEL=qwen2.5:3b`, without quotes.

For Claude, set `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` instead.

### Use it from Claude Code

`.mcp.json` registers the MCP server. Open this folder in Claude Code and ask, for example, "Which property has the most rent in arrears?" The role comes from `POA_TOKEN`, so the model cannot change it.

## Tests

```bash
python -m pytest -q      # pipeline, permissions, guardrails, API, MCP
python -m evals.run      # 12 dev and 8 held-out questions
```

| Planner | Evaluation | Dev | Held-out |
|---|---|---|---|
| Offline keyword rules | current | 12/12 | 7/8 |
| `llama3.2:3b` through Ollama, before the fixes below | first version, tool choice only | 5/12 | not run |
| `llama3.2:3b` through Ollama, after the fixes | current* | 9/12 | 6/8 |

\* One of the three dev failures was a grading error: the model correctly listed the tenants who owe rent, but the check did not accept that form. The check has since been corrected; the scores are left as they were run. With 20 questions and one run, treat them as indicative.

The keyword scores are a regression test, not a measure of language-model quality.

### What the first run with a real model showed

`llama3.2:3b` passed 5 of 12. The failure report led to these changes:

| What the model did | Change |
|---|---|
| Sent a list of properties where one was expected | Tools accept a list. Every item is checked against the user's permissions |
| Sent `None` for arguments it wanted to leave out | Treated as omitted |
| Used P04 for Harbour Storage, which is P05 | Tools accept property names. The evaluation now checks the property |
| Called 93.8% (April) the current occupancy; it was 87.5% | The trend tool returns `latest`. The evaluation now checks the figure |
| Answered an arrears question with maintenance data | The prompt lists what the role cannot access. This did not solve it, see below |
| Reported a rejected argument as "access denied" | The error names the argument and asks for a corrected call |

The current evaluation is stricter in what it checks but accepts either occupancy tool for two questions, so its scores are not directly comparable with the first run.

### What still fails with this model

- **Not declining.** Asked by an executive who is in arrears, it takes collection figures and presents them as arrears. No tenant data is exposed, and the figure check withheld both answers.
- **The figure check is blunt.** It withheld a trend answer because "above 80%" is not a number in the data.

## Limits

- Sign-in uses fixed demo tokens. Real use needs an identity provider.
- Approvals are held in memory and are lost on restart.
- The figure check confirms that a number exists in the data, not that it has the right label.
- The pipeline follows the bronze/silver/gold pattern used in Microsoft Fabric, but runs on DuckDB. It has not been deployed to Fabric or Azure.

Built with AI-assisted development (Claude).
