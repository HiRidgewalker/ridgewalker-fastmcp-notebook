"""MCP Client 层：发现工具、转换接口定义、通过 MCP 调用工具。"""

import json
from typing import Any

from fastmcp import Client


async def discover_tools(client: Client) -> list[dict[str, Any]]:
    """将 MCP 工具定义转换为 Chat Completions 的 function tools 格式。"""
    mcp_tools = await client.list_tools()
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description or "",
                "parameters": tool.input_schema,
            },
        }
        for tool in mcp_tools
    ]


async def call_tool(client: Client, name: str, arguments: dict[str, Any]) -> str:
    """工具在 Server 进程中执行；这里将结果转换成模型可接收的文本。"""
    result = await client.call_tool(name, arguments, timeout=10)
    if result.data is not None:
        return json.dumps(result.data, ensure_ascii=False)
    # 第一阶段只处理文本结果；没有结构化结果时读取 MCP 文本内容块。
    return "\n".join(block.text for block in result.content if block.type == "text")
