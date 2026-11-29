"""MCP Host 层：持有对话历史，调用模型，调度模型请求的工具调用。"""

import json
from typing import Any

from fastmcp import Client
from openai import AsyncOpenAI

from mcp_client import call_tool


SYSTEM_PROMPT = """你是帮助用户学习 MCP 的中文助手。
涉及加法和乘法时必须使用提供的工具，不要自行计算。
复合运算按依赖顺序调用工具，拿到前一步结果后再进行下一步。
工具返回错误时如实处理，不要编造成功结果。
普通聊天直接回答；最后用中文说明结果。"""


class AgentHost:
    def __init__(
        self,
        llm: AsyncOpenAI,
        mcp: Client,
        model: str,
        tools: list[dict[str, Any]],
        max_rounds: int = 8,
    ) -> None:
        self.llm = llm
        self.mcp = mcp
        self.model = model
        self.tools = tools
        self.tool_names = {tool["function"]["name"] for tool in tools}
        self.max_rounds = max_rounds
        self.messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT}
        ]

    async def answer(self, user_text: str) -> str:
        # 完整回答成功后才保存历史，失败的半轮对话不会污染下一次输入。
        messages = [*self.messages, {"role": "user", "content": user_text}]
        for round_number in range(1, self.max_rounds + 1):
            print(f"[host] 第 {round_number} 次请求模型", flush=True)
            completion = await self.llm.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=self.tools,
                tool_choice="auto",
            )
            if not completion.choices:
                raise RuntimeError("模型没有返回 choices，请检查服务的 Chat Completions 兼容性。")
            message = completion.choices[0].message

            if not message.tool_calls:
                if not message.content:
                    raise RuntimeError("模型没有返回文本或工具调用，请检查模型是否支持工具调用。")
                messages.append({"role": "assistant", "content": message.content})
                self.messages = messages
                return message.content

            # 必须先保存 assistant 的 tool_calls，再追加对应的 role=tool 消息。
            messages.append(
                {
                    "role": "assistant",
                    "content": message.content,
                    "tool_calls": [
                        tool_call.model_dump(include={"id", "type", "function"})
                        for tool_call in message.tool_calls
                    ],
                }
            )
            for tool_call in message.tool_calls:
                if tool_call.type != "function":
                    raise RuntimeError("第一阶段仅支持 function 类型的工具调用。")
                name = tool_call.function.name
                try:
                    if name not in self.tool_names:
                        raise ValueError(f"服务器未提供工具：{name}")
                    arguments = json.loads(tool_call.function.arguments)
                    if not isinstance(arguments, dict):
                        raise ValueError("工具参数必须是 JSON 对象。")
                    print(f"[mcp client] 调用 {name}，参数：{arguments}", flush=True)
                    result = await call_tool(self.mcp, name, arguments)
                    print(f"[mcp client] 结果：{result}", flush=True)
                except Exception as exc:
                    # 把错误也作为工具结果传回模型，让它能够修正参数。
                    result = json.dumps({"error": str(exc)}, ensure_ascii=False)
                    print(f"[mcp client] 工具错误：{result}", flush=True)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": result,
                    }
                )

        raise RuntimeError(f"本轮达到 {self.max_rounds} 次模型请求上限，已停止。")
