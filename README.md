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

For Claude, set `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` instead.

### Use it from Claude Code

`.mcp.json` registers the MCP server. Open this folder in Claude Code and ask, for example, "Which property has the most rent in arrears?" The role comes from `POA_TOKEN`, so the model cannot change it.

## Tests

```bash
python -m pytest -q      # pipeline, permissions, guardrails, API, MCP
python -m evals.run      # 12 golden questions
```

The evaluation passes 12/12 with the offline keyword rules. That is a regression test, not a measure of language-model quality. Run it with a model configured to get that figure.

## Limits

- Sign-in uses fixed demo tokens. Real use needs an identity provider.
- Approvals are held in memory and are lost on restart.
- The figure check confirms that a number exists in the data, not that it has the right label.
- The pipeline follows the bronze/silver/gold pattern used in Microsoft Fabric, but runs on DuckDB. It has not been deployed to Fabric or Azure.

Built with AI-assisted development (Claude).
