"""不调用模型，单独验证 MCP 连接、工具发现与工具执行。"""

import asyncio
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from fastmcp import Client
from mcp_client import call_tool, discover_tools


async def main() -> None:
    load_dotenv(Path(__file__).with_name(".env"))
    url = os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8000/mcp")
    async with Client(url, timeout=10, init_timeout=10) as client:
        tools = await discover_tools(client)
        print("发现工具，并转换成 Chat Completions 工具定义：")
        print(json.dumps(tools, ensure_ascii=False, indent=2))
        total = await call_tool(client, "add", {"a": 12, "b": 30})
        product = await call_tool(client, "multiply", {"a": json.loads(total), "b": 2})
        assert json.loads(total) == 42
        assert json.loads(product) == 84
        print(f"add(12, 30) = {total}")
        print(f"multiply(42, 2) = {product}")
        print("MCP 检查通过：连接、发现、参数转换、两次工具调用均成功。")


if __name__ == "__main__":
    asyncio.run(main())
