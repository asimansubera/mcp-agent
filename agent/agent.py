"""
Agentic MCP Client - interactive REPL.
Type a task, the agent executes it using MCP tools, then prompts for the next task.
Conversation history is preserved across tasks within the same session.

Run: python agent/agent.py
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent
from openai import OpenAI
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolParam
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
)

SERVER_SCRIPT = Path(__file__).parent.parent / "server" / "server.py"

SYSTEM_PROMPT = """You are an autonomous agent with access to filesystem and database tools.

Your capabilities:
- Create directories in the workspace
- Delete directories (use recursive=True for non-empty directories)
- Write files with content
- Read files from the workspace
- Delete individual files
- Write key-value notes to a SQLite database
- Read/query notes from the SQLite database
- Delete a single note by key from the SQLite database
- Clear all notes from the SQLite database

When given a task:
1. Break it down into steps
2. Use the appropriate tools in sequence
3. Use results from previous tool calls to inform next steps
4. Provide a clear final summary of what was accomplished

Always think step by step before acting."""


async def run_task(
    task: str,
    session: ClientSession,
    openai_client: OpenAI,
    openai_tools: list[ChatCompletionToolParam],
    messages: list[ChatCompletionMessageParam],
    max_steps: int = 15,
) -> str:
    """Run one task inside an existing MCP session, appending to shared history."""

    messages.append({"role": "user", "content": task})

    print(f"\n{'='*60}")
    print(f"Task: {task}")
    print(f"{'='*60}")

    step = 0
    while step < max_steps:
        step += 1
        print(f"\n>> Step {step}")

        response = openai_client.chat.completions.create(
            model="o4-mini",
            messages=messages,
            tools=openai_tools,
            tool_choice="auto",
        )

        message = response.choices[0].message
        finish_reason = response.choices[0].finish_reason

        # ── Agent is done ─────────────────────────────────────────────────
        if finish_reason == "stop" or not message.tool_calls:
            answer = message.content or ""
            messages.append({"role": "assistant", "content": answer})
            print(f"\n{'='*60}")
            print("Done")
            print(f"{'='*60}")
            print(answer)
            print(f"\nCompleted in {step} step(s)")
            return answer

        # ── Agent calls tools ─────────────────────────────────────────────
        messages.append(message)  # type: ignore[arg-type]

        for tool_call in message.tool_calls:
            # narrow to ChatCompletionMessageToolCall which has .function
            if not isinstance(tool_call, ChatCompletionMessageToolCall):
                continue

            func_name: str = tool_call.function.name
            func_args: dict[str, Any] = json.loads(tool_call.function.arguments)

            print(f"    tool:   {func_name}({json.dumps(func_args, ensure_ascii=False)})")

            result = await session.call_tool(func_name, func_args)

            # result.content is list[TextContent | ImageContent | AudioContent | ...]
            # use isinstance to safely narrow to only TextContent items
            result_text = " ".join(
                item.text
                for item in result.content
                if isinstance(item, TextContent)
            )

            print(f"    result: {result_text}")

            messages.append({
                "role":         "tool",
                "tool_call_id": tool_call.id,
                "content":      result_text,
            })

    return "ERROR: max steps reached without final answer."


async def main() -> None:
    """Interactive REPL - one persistent MCP session for the whole conversation."""

    server_params = StdioServerParameters(
        command="python",
        args=[str(SERVER_SCRIPT)],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools_result = await session.list_tools()
            openai_tools: list[ChatCompletionToolParam] = [
                ChatCompletionToolParam(
                    type="function",
                    function={
                        "name": tool.name,
                        "description": tool.description or "",
                        "parameters": tool.inputSchema,
                    },
                )
                for tool in tools_result.tools
            ]

            openai_client = OpenAI()

            # conversation history — persists across all tasks in this session
            messages: list[ChatCompletionMessageParam] = [
                {"role": "system", "content": SYSTEM_PROMPT},
            ]

            print("\n" + "="*60)
            print("MCP Agent - interactive mode")
            print(f"Tools: {[t['function']['name'] for t in openai_tools]}")
            print("Type a task and press Enter. Type 'exit' or 'quit' to stop.")
            print("="*60)

            # ── REPL loop ─────────────────────────────────────────────────
            while True:
                try:
                    print()
                    task = input("You: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print("\nGoodbye!")
                    break

                if not task:
                    continue

                if task.lower() in {"exit", "quit", "bye", "q"}:
                    print("Goodbye!")
                    break

                if task.lower() in {"history", "h"}:
                    print(f"\nConversation has {len(messages)} message(s):")
                    for i, m in enumerate(messages):
                        role = m.get("role", "?")
                        content = str(m.get("content", ""))[:80]
                        print(f"  [{i}] {role}: {content}")
                    continue

                if task.lower() in {"clear", "reset"}:
                    messages.clear()
                    messages.append({"role": "system", "content": SYSTEM_PROMPT})
                    print("Conversation history cleared.")
                    continue

                await run_task(
                    task=task,
                    session=session,
                    openai_client=openai_client,
                    openai_tools=openai_tools,
                    messages=messages,
                )


if __name__ == "__main__":
    asyncio.run(main())