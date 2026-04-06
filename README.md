# MCP Agent

A local **FastMCP server + OpenAI agentic loop** — the agent receives
a plain-English task, autonomously decides which tools to call, chains
results across steps, and produces a final answer.

- **[FastMCP](https://github.com/modelcontextprotocol/python-sdk)** — server (part of the official MCP Python SDK)
- **MCP Python SDK** (`mcp`) — `ClientSession` + `StdioServerParameters` in the agent
- **OpenAI `o4-mini`** — reasoning and autonomous tool use
- **SQLite** — persistent key-value storage (idempotent across runs)
- **Docker** — containerised runs

---

## Project Structure

```
mcp-agent/
├── server/
│   └── server.py   ← FastMCP server: 6 tools (filesystem + SQLite)
├── agent/
│   └── agent.py    ← Agentic loop: OpenAI reasons & chains MCP tools
├── workspace/      ← Created at runtime (files + data.db land here)
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## The 6 Tools (server.py)

| Tool | What it does | Idempotent? |
|------|-------------|-------------|
| `create_directory` | Create a dir (and parents) in the workspace | ✅ `exist_ok=True` |
| `write_file` | Write text to a file (always overwrites) | ✅ overwrites |
| `read_file` | Read text from a file | ✅ read-only |
| `db_write` | Upsert a key-value note into SQLite | ✅ `ON CONFLICT UPDATE` |
| `db_read` | Query notes (optional key filter) | ✅ read-only |
| `db_delete` | Delete a note by key | ✅ no-op if missing |

**Running `agent.py` multiple times is safe.** `db_write` uses `INSERT … ON CONFLICT(key) DO UPDATE`
so the same key is never duplicated — it is updated in place. Files are always overwritten.

SQLite is created automatically at `MCP_DB_PATH` on first use. No setup required.

---

## How It Works

```
You run:  python agent/agent.py
                │
                ▼
         agent.py starts
                │
                ▼  StdioServerParameters spawns subprocess
         server.py starts (child process, never run manually)
                │
                ▼
  agent.py ◄── JSON-RPC 2.0 over stdio ──► server.py
                │
                ▼  OpenAI agentic loop
  o4-mini decides which tools to call
  tool results feed back as context
  loop runs until finish_reason == "stop"
                │
                ▼
         Final answer printed
         server.py killed automatically
```

### `mcp.run()` in server.py

```python
if __name__ == "__main__":
    mcp.run(transport="stdio")   # blocking — correct for subprocess mode
```

`mcp.run()` is correct here because the server is always launched as a subprocess
by the agent. There is no outer async loop to conflict with.

---

## Quick Start — macOS

```bash
# 1. Clone and enter
git clone https://github.com/YOUR_USERNAME/mcp-agent.git
cd mcp-agent

# 2. Virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Set OpenAI key
cp .env.example .env
# edit .env → paste your OPENAI_API_KEY
export $(cat .env | xargs)

# 5. Run the agent
python agent/agent.py
```

Expected output:
```
##############################################################
# DEMO TASK 1
##############################################################

============================================================
🤖 AGENT STARTING
============================================================
📋 Task: Create a directory called 'project/docs', write a README...
🔧 Tools: ['create_directory', 'write_file', 'read_file', 'db_write', 'db_read', 'db_delete']
============================================================

🔄 Step 1
   🛠  create_directory({"path": "project/docs"})
   📤  ✅ Directory created: /tmp/mcp_workspace/project/docs
🔄 Step 2
   🛠  write_file({"path": "project/docs/README.md", "content": "..."})
   📤  ✅ File written: /tmp/mcp_workspace/project/docs/README.md
🔄 Step 3
   🛠  db_write({"key": "project", "value": "DataPipeline initialized"})
   📤  ✅ DB upserted — key='project', value='DataPipeline initialized'
...

============================================================
✅ AGENT FINAL ANSWER
============================================================
All tasks completed successfully.

📊 Completed in 5 agentic step(s)
```

---

## Docker

```bash
# Build
docker build -t mcp-agent .

# Run (pass your key)
docker run --rm -e OPENAI_API_KEY=sk-... mcp-agent
```

### Docker Compose

```bash
cp .env.example .env   # fill in OPENAI_API_KEY
docker compose up
```

The `mcp_workspace` volume persists files and `data.db` across container runs.

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `OPENAI_API_KEY` | *(required)* | Your OpenAI API key |
| `MCP_WORKSPACE` | `/tmp/mcp_workspace` | Where files are created |
| `MCP_DB_PATH` | `/tmp/mcp_workspace/data.db` | SQLite database path |

Inspect the DB directly:
```bash
sqlite3 /tmp/mcp_workspace/data.db "SELECT * FROM notes;"
```

---

## Dependencies

```
mcp>=1.0.0      # MCP SDK — FastMCP server + ClientSession in agent
openai>=1.30.0  # OpenAI SDK — typed ChatCompletion + tool call loop
httpx>=0.27.0   # HTTP transport used internally by mcp
```

`FastMCP` ships inside the `mcp` package as `mcp.server.fastmcp` — no separate install needed.

---

## Extending

- **Add a tool** — add a `@mcp.tool()` function to `server.py`; FastMCP registers it automatically
- **Change the task** — edit the `tasks` list in `agent/agent.py`
- **Switch LLM** — replace `OpenAI()` in `agent.py` with Anthropic or Gemini
- **Remote server** — change `mcp.run(transport="stdio")` to `mcp.run(transport="streamable-http")`
  and swap `StdioServerParameters` + `stdio_client` for `sse_client` with an HTTP URL