# MCP Agent

A multi-agent system built on **FastMCP** and **OpenAI** — an orchestrator delegates
tasks to specialist agents, each connected to its own MCP server.

- **[FastMCP](https://github.com/modelcontextprotocol/python-sdk)** — local server (filesystem + SQLite)
- **[open-meteo-mcp-server](https://github.com/cmer81/open-meteo-mcp)** — weather, air quality, geocoding (no API key)
- **MCP Python SDK** (`mcp`) — `ClientSession` + `StdioServerParameters` in all agents
- **OpenAI `o4-mini`** — reasoning and autonomous tool use
- **Docker** — containerised runs

---

## Project Structure

```
mcp-agent/
├── server/
│   └── server.py            <- FastMCP server: 9 tools (filesystem + SQLite)
├── agent/
│   └── agent.py             <- Single-server interactive REPL (local tools only)
├── agents/
│   ├── base_agent.py        <- Shared agentic loop logic all specialists inherit
│   ├── local_agent.py       <- Specialist: filesystem + SQLite
│   ├── openmeteo_agent.py   <- Specialist: weather, air quality, geocoding
│   └── orchestrator.py      <- Routes tasks between specialists
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## Two Ways to Run

### Option A — Single agent (local tools only)
Direct interactive loop against `server/server.py`. No orchestrator, no external servers.

```bash
python agent/agent.py
```

### Option B — Orchestrator (recommended)
Orchestrator + two specialist agents: local filesystem/DB and OpenMeteo weather.

```bash
python -m agents.orchestrator
```

---

## Architecture: Orchestrator Pattern

```
You type a task
      |
      v
  orchestrator.py  (OpenAI o4-mini)
  - reads task
  - decides which agent(s) to delegate to
  - calls delegate_to_agent(agent_name, sub_task)
      |
      |---> LocalAgent --------> server/server.py  (FastMCP, stdio)
      |         9 tools: files, directories, SQLite
      |
      |---> OpenMeteoAgent ----> npx open-meteo-mcp-server  (stdio, no API key)
                6 tools: forecast, archive, air quality, marine, elevation, geocoding
```

Key design decisions:
- **One MCP server per agent** — each specialist owns exactly one server
- **Agents only use tools** — they never write scripts, run shell commands, or generate code
- **Orchestrator passes data explicitly** — agents have no shared memory; context is passed in the sub_task string
- **Tool-only enforcement** — system prompts explicitly forbid agents from suggesting external scripts or commands

---

## The 9 Local Tools (server/server.py)

| Tool | What it does | Safe to repeat? |
|------|-------------|-----------------|
| `create_directory` | Create a dir and parents | Yes — `exist_ok=True` |
| `delete_directory` | Delete a dir (recursive=True for non-empty) | Yes — no-op if missing |
| `write_file` | Write text to a file | Yes — always overwrites |
| `read_file` | Read text from a file | Yes — read only |
| `delete_file` | Delete a file | Yes — no-op if missing |
| `db_write` | Upsert a key-value note in SQLite | Yes — `ON CONFLICT UPDATE` |
| `db_read` | Query notes (optional key filter) | Yes — read only |
| `db_delete` | Delete one note by key | Yes — no-op if missing |
| `db_clear` | Delete all notes | Yes — always succeeds |

SQLite is created automatically on first use. `db_write` uses upsert so running the agent
multiple times never creates duplicate rows.

## The 6 Weather Tools (open-meteo-mcp-server)

| Tool | What it does |
|------|-------------|
| `weather_forecast` | 7-day hourly/daily forecast for any location |
| `weather_archive` | Historical weather from 1940 to present |
| `air_quality` | PM2.5, PM10, ozone, UV index, pollen |
| `marine_weather` | Wave height, period, sea surface temperature |
| `elevation` | Altitude in metres for any coordinates |
| `geocoding` | City name to latitude/longitude |

No API key. No account. Powered by [Open-Meteo](https://open-meteo.com/) — a free, open-source weather API.

---

## How the Orchestrator Works

The orchestrator has exactly **one tool**: `delegate_to_agent(agent_name, sub_task)`.

It never calls weather or filesystem tools directly. Instead:

1. LLM reads the task and decides which specialist to use
2. Calls `delegate_to_agent` with a clear sub-task string
3. The specialist agent runs its own agentic loop against its MCP server
4. Returns a plain-text result to the orchestrator
5. Orchestrator uses that result to plan the next delegation
6. Repeats until done, then synthesises a final answer

### Example — fetch weather and save to DB

```
You: get the 3-day forecast for Mumbai and save each day to the database

>> Orchestrator step 1
   -> Delegating to [openmeteo]
      Sub-task: get coordinates for Mumbai then fetch 3-day weather forecast
      [OpenMeteoAgent] step 1  tool: geocoding({"name": "Mumbai"})
      [OpenMeteoAgent] step 2  tool: weather_forecast({"latitude": 19.07, ...})
      [OpenMeteoAgent] done in 2 step(s)

>> Orchestrator step 2
   -> Delegating to [local]
      Sub-task: save these 3 forecast records to the database:
                day1: Mumbai 2026-04-06 max 34C min 27C humidity 72%
                day2: Mumbai 2026-04-07 max 33C min 26C humidity 75%
                day3: Mumbai 2026-04-08 max 32C min 26C humidity 78%
      [LocalAgent] step 1  tool: db_write({"key": "mumbai_2026-04-06", "value": "..."})
      [LocalAgent] step 2  tool: db_write({"key": "mumbai_2026-04-07", "value": "..."})
      [LocalAgent] step 3  tool: db_write({"key": "mumbai_2026-04-08", "value": "..."})
      [LocalAgent] done in 3 step(s)

>> Orchestrator step 3 -> stop
   Fetched 3-day Mumbai forecast and saved all 3 records to SQLite.
```

---

## Quick Start — macOS

### Prerequisites

```bash
# Python 3.10+
python3 --version

# Node.js (for npx open-meteo-mcp-server)
node --version    # v18 or later
```

### Setup

```bash
git clone https://github.com/YOUR_USERNAME/mcp-agent.git
cd mcp-agent

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env -> paste OPENAI_API_KEY
export $(cat .env | xargs)
```

### Run single agent (local tools only)

```bash
python agent/agent.py
```

```
MCP Agent - interactive mode
Tools: ['create_directory', 'delete_directory', 'write_file', 'read_file',
        'delete_file', 'db_write', 'db_read', 'db_delete', 'db_clear']
Type a task and press Enter. Type 'exit' to stop.

You: create a directory called reports and write a summary file in it
>> Step 1
    tool:   create_directory({"path": "reports"})
    result: OK: directory created: /tmp/mcp_workspace/reports
>> Step 2
    tool:   write_file({"path": "reports/summary.txt", "content": "..."})
    result: OK: file written: /tmp/mcp_workspace/reports/summary.txt
Done
```

### Run orchestrator (local + weather)

```bash
python -m agents.orchestrator
```

```
MCP Orchestrator - interactive mode
Agents: ['local', 'openmeteo']
Type a task and press Enter. Type 'exit' to stop.
Commands: 'history', 'clear', 'agents'

You: what is the air quality in Delhi today and save it to the database
```

### Built-in commands

| Command | What it does |
|---------|-------------|
| `exit` / `quit` | Stop |
| `history` | Show full conversation history |
| `clear` | Wipe conversation, start fresh |
| `agents` | List available agents and descriptions |

---

## Docker

```bash
# Build
docker build -t mcp-agent .

# Run single agent
docker run --rm -e OPENAI_API_KEY=sk-... mcp-agent python agent/agent.py

# Run orchestrator
docker run --rm -e OPENAI_API_KEY=sk-... mcp-agent python -m agents.orchestrator
```

### Docker Compose

```bash
cp .env.example .env   # fill in OPENAI_API_KEY
docker compose up
```

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `OPENAI_API_KEY` | *(required)* | Your OpenAI API key |
| `MCP_WORKSPACE` | `/tmp/mcp_workspace` | Where files are created |
| `MCP_DB_PATH` | `/tmp/mcp_workspace/data.db` | SQLite database path |

Inspect the DB:
```bash
sqlite3 /tmp/mcp_workspace/data.db "SELECT * FROM notes;"
```

---

## Dependencies

```
mcp>=1.0.0      # MCP SDK: FastMCP server + ClientSession
openai>=1.30.0  # OpenAI SDK: typed ChatCompletion + tool call loop
httpx>=0.27.0   # HTTP transport used internally by mcp
```

`open-meteo-mcp-server` runs via `npx` — no pip install needed, just Node.js.
`FastMCP` ships inside `mcp` as `mcp.server.fastmcp` — no separate install needed.

---

## Adding a New Agent

1. Create `agents/my_agent.py` extending `BaseAgent`:

```python
from mcp import StdioServerParameters
from openai import OpenAI
from agents.base_agent import BaseAgent

class MyAgent(BaseAgent):
    name = "MyAgent"
    system_prompt = """You are a specialist for X.
    Your tools: ...
    CRITICAL: only use tools, never generate scripts."""

    def __init__(self, openai_client: OpenAI) -> None:
        super().__init__(openai_client)
        self.server_params = StdioServerParameters(
            command="npx",
            args=["-y", "my-mcp-server-package"],
        )
```

2. Register it in `agents/orchestrator.py`:

```python
from agents.my_agent import MyAgent

def _build_agents(openai_client):
    return {
        "local":     LocalAgent(openai_client),
        "openmeteo": OpenMeteoAgent(openai_client),
        "myagent":   MyAgent(openai_client),   # add here
    }

AGENT_DESCRIPTIONS = {
    ...
    "myagent": "Handles X, Y, Z tasks.",      # add here
}
```

That is all. The orchestrator discovers it automatically on next run.