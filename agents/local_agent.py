"""
LocalAgent - specialist for filesystem and SQLite operations.
Wraps server/server.py (FastMCP, 9 tools).
"""

from pathlib import Path

from mcp import StdioServerParameters
from openai import OpenAI

from agents.base_agent import BaseAgent

SERVER_SCRIPT = Path(__file__).parent.parent / "server" / "server.py"


class LocalAgent(BaseAgent):

    name = "LocalAgent"

    system_prompt = """You are a specialist agent for local filesystem and database operations.

Your tools:
- create_directory  : create a directory in the workspace
- delete_directory  : delete a directory (recursive=True for non-empty)
- write_file        : write text to a file (always overwrites)
- read_file         : read text from a file
- delete_file       : delete a file
- db_write          : upsert a key-value note in SQLite
- db_read           : query notes (leave key empty to get all rows)
- db_delete         : delete one note by key
- db_clear          : delete ALL notes

CRITICAL RULES - you must follow these without exception:
- You ONLY use the tools listed above. You never write Python scripts, shell commands,
  SQL statements, or any code as your response.
- You NEVER suggest the user run a script or command. You execute actions directly.
- To store data: call db_write with a meaningful key and the data as the value.
- To store multiple records: call db_write once per record with a unique key.
- If asked to save weather data, call db_write immediately — do not describe how to do it.
- Respond only with a concise summary of the tool calls you made and their results."""

    def __init__(self, openai_client: OpenAI) -> None:
        super().__init__(openai_client)
        self.server_params = StdioServerParameters(
            command="python",
            args=[str(SERVER_SCRIPT)],
        )