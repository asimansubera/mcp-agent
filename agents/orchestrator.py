"""
Orchestrator - routes tasks to specialist agents.

Agents:
  local      - filesystem + SQLite (server/server.py)
  openmeteo  - weather, air quality, geocoding (open-meteo-mcp-server, no API key)

Flow:
  1. User types a task
  2. Orchestrator LLM reads task + available agents
  3. LLM calls delegate_to_agent(agent_name, sub_task) one or more times
  4. Each delegation runs the specialist agent and returns its result
  5. Orchestrator synthesises all results into a final answer

Adding a new agent:
  1. Create agents/my_agent.py extending BaseAgent
  2. Add it to AGENT_DESCRIPTIONS and _build_agents() below
  3. That is all — orchestrator discovers it automatically
"""

import asyncio
import json
from typing import Any

from openai import OpenAI
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolParam
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
)

from agents.local_agent import LocalAgent
from agents.openmeteo_agent import OpenMeteoAgent


# ── agent registry ─────────────────────────────────────────────────────────────
def _build_agents(openai_client: OpenAI) -> dict:
    return {
        "local":     LocalAgent(openai_client),
        "openmeteo": OpenMeteoAgent(openai_client),
    }


AGENT_DESCRIPTIONS = {
    "local": (
        "Handles local filesystem and SQLite database tasks: "
        "create/delete directories and files, read/write files, "
        "store and query key-value notes in SQLite."
    ),
    "openmeteo": (
        "Handles weather and environmental data: current weather, "
        "7-day forecasts, historical weather, air quality (PM2.5, UV index, pollen), "
        "marine weather, elevation, and city geocoding. No API key required."
    ),
}


# ── orchestrator system prompt ─────────────────────────────────────────────────
def _build_system_prompt(available_agents: list[str]) -> str:
    agent_lines = "\n".join(
        f"  - {name}: {AGENT_DESCRIPTIONS.get(name, 'specialist agent')}"
        for name in available_agents
    )
    return f"""You are an orchestrator that coordinates specialist agents to complete tasks.

Available agents:
{agent_lines}

You have one tool: delegate_to_agent(agent_name, sub_task)
  - agent_name : one of {available_agents}
  - sub_task   : a clear, self-contained instruction for that agent

CRITICAL RULES - you must follow these without exception:
- Agents ONLY execute actions using their MCP tools. They do NOT write scripts or code.
- When you delegate to the local agent to save data, it will call db_write directly.
  Do NOT ask it to "create a script" or "write a Python file". Say "save this to the database".
- Pass the actual data content in the sub_task string so the agent can store it immediately.
- Never suggest running external commands or scripts. All work happens through MCP tools.
- Delegate one sub-task per tool call.
- Always end with a clear summary of what was actually accomplished via tool calls."""


# ── delegate tool definition ───────────────────────────────────────────────────
def _delegate_tool(available_agents: list[str]) -> ChatCompletionToolParam:
    return ChatCompletionToolParam(
        type="function",
        function={
            "name": "delegate_to_agent",
            "description": "Delegate a sub-task to a specialist agent and get back the result.",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent_name": {
                        "type": "string",
                        "enum": available_agents,
                        "description": "Which specialist agent to delegate to",
                    },
                    "sub_task": {
                        "type": "string",
                        "description": (
                            "A clear, self-contained instruction for the agent. "
                            "Include all context the agent needs."
                        ),
                    },
                },
                "required": ["agent_name", "sub_task"],
            },
        },
    )


# ── orchestrator loop ──────────────────────────────────────────────────────────
async def run_orchestrator(
    task: str,
    agents: dict,
    openai_client: OpenAI,
    messages: list[ChatCompletionMessageParam],
    max_steps: int = 20,
) -> str:
    available_agents = list(agents.keys())
    delegate_tool = _delegate_tool(available_agents)

    messages.append({"role": "user", "content": task})

    print(f"\n{'='*60}")
    print(f"Task: {task}")
    print(f"{'='*60}")

    step = 0
    while step < max_steps:
        step += 1
        print(f"\n>> Orchestrator step {step}")

        response = openai_client.chat.completions.create(
            model="o4-mini",
            messages=messages,
            tools=[delegate_tool],
            tool_choice="auto",
        )

        message = response.choices[0].message
        finish_reason = response.choices[0].finish_reason

        # ── done ──────────────────────────────────────────────────────────
        if finish_reason == "stop" or not message.tool_calls:
            answer = message.content or ""
            messages.append({"role": "assistant", "content": answer})
            print(f"\n{'='*60}")
            print("Done")
            print(f"{'='*60}")
            print(answer)
            print(f"\nCompleted in {step} orchestrator step(s)")
            return answer

        # ── delegate ──────────────────────────────────────────────────────
        messages.append(message)  # type: ignore[arg-type]

        for tool_call in message.tool_calls:
            if not isinstance(tool_call, ChatCompletionMessageToolCall):
                continue

            args: dict[str, Any] = json.loads(tool_call.function.arguments)
            agent_name: str = args["agent_name"]
            sub_task: str   = args["sub_task"]

            print(f"\n   -> Delegating to [{agent_name}]")
            print(f"      Sub-task: {sub_task}")

            if agent_name not in agents:
                agent_result = f"ERROR: agent '{agent_name}' is not available."
            else:
                agent_result = await agents[agent_name].run(sub_task)

            preview = agent_result[:200] + ("..." if len(agent_result) > 200 else "")
            print(f"\n   <- [{agent_name}] returned: {preview}")

            messages.append({
                "role":         "tool",
                "tool_call_id": tool_call.id,
                "content":      agent_result,
            })

    return "ERROR: max orchestrator steps reached."


# ── interactive REPL ───────────────────────────────────────────────────────────
async def main() -> None:
    openai_client = OpenAI()
    agents = _build_agents(openai_client)
    available_agents = list(agents.keys())

    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": _build_system_prompt(available_agents)},
    ]

    print("\n" + "="*60)
    print("MCP Orchestrator - interactive mode")
    print(f"Agents: {available_agents}")
    print("Type a task and press Enter. Type 'exit' to stop.")
    print("Commands: 'history', 'clear', 'agents'")
    print("="*60)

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
            messages.append({
                "role": "system",
                "content": _build_system_prompt(available_agents),
            })
            print("Conversation history cleared.")
            continue

        if task.lower() in {"agents", "a"}:
            for name in available_agents:
                print(f"  {name}: {AGENT_DESCRIPTIONS.get(name, '')}")
            continue

        await run_orchestrator(
            task=task,
            agents=agents,
            openai_client=openai_client,
            messages=messages,
        )


if __name__ == "__main__":
    asyncio.run(main())