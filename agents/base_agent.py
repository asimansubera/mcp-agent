"""
BaseAgent - shared logic for all specialist agents.

Every specialist agent:
  - connects to exactly one MCP server via stdio
  - exposes a run(task) method that executes an agentic loop
  - returns a plain string result back to the orchestrator
"""

import json
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent
from openai import OpenAI
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolParam
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
)


class BaseAgent:
    """
    Specialist agent that owns one MCP server and executes tasks against it.

    Subclasses set:
        name          : display name used in orchestrator logs
        server_params : StdioServerParameters pointing at the MCP server
        system_prompt : tells the LLM what this agent specialises in
    """

    name: str = "BaseAgent"
    server_params: StdioServerParameters
    system_prompt: str = "You are a helpful agent."
    max_steps: int = 15

    def __init__(self, openai_client: OpenAI) -> None:
        self.openai_client = openai_client

    async def run(self, task: str) -> str:
        """
        Connect to the MCP server, execute the task, return the result.
        A fresh MCP session is opened for each task — stateless by design.
        """
        async with stdio_client(self.server_params) as (read, write):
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

                messages: list[ChatCompletionMessageParam] = [
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user",   "content": task},
                ]

                step = 0
                while step < self.max_steps:
                    step += 1
                    print(f"      [{self.name}] step {step}")

                    response = self.openai_client.chat.completions.create(
                        model="o4-mini",
                        messages=messages,
                        tools=openai_tools,
                        tool_choice="auto",
                    )

                    message = response.choices[0].message
                    finish_reason = response.choices[0].finish_reason

                    if finish_reason == "stop" or not message.tool_calls:
                        result = message.content or ""
                        print(f"      [{self.name}] done in {step} step(s)")
                        return result

                    messages.append(message)  # type: ignore[arg-type]

                    for tool_call in message.tool_calls:
                        if not isinstance(tool_call, ChatCompletionMessageToolCall):
                            continue

                        func_name: str = tool_call.function.name
                        func_args: dict[str, Any] = json.loads(
                            tool_call.function.arguments
                        )

                        print(f"      [{self.name}] tool: {func_name}({json.dumps(func_args, ensure_ascii=False)})")

                        result_obj = await session.call_tool(func_name, func_args)
                        result_text = " ".join(
                            item.text
                            for item in result_obj.content
                            if isinstance(item, TextContent)
                        )

                        print(f"      [{self.name}] result: {result_text}")

                        messages.append({
                            "role":         "tool",
                            "tool_call_id": tool_call.id,
                            "content":      result_text,
                        })

                return "ERROR: max steps reached without final answer."