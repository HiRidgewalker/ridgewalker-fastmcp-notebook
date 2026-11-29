"""项目 2：命令行入口，组装 MCP Client、模型客户端和 Host。"""

import argparse
import asyncio
import os
import signal
import sys
from pathlib import Path

from dotenv import load_dotenv
from fastmcp import Client
from host import AgentHost
from mcp_client import discover_tools
from openai import AsyncOpenAI


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value or value.startswith("replace-with-"):
        raise ValueError(f"请先在 agent/.env 中设置真实的 {name}。")
    return value


async def main() -> None:
    parser = argparse.ArgumentParser(description="使用 MCP 工具的简单命令行 Agent")
    parser.add_argument("--once", help="只处理这一条输入后退出；省略时进入连续对话")
    args = parser.parse_args()
    # 固定读取本项目 .env；已有 shell 环境变量优先，不依赖启动目录。
    load_dotenv(Path(__file__).with_name(".env"))
    api_key = required_env("OPENAI_API_KEY")
    model = required_env("OPENAI_MODEL")
    base_url = required_env("OPENAI_BASE_URL")
    mcp_url = os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8000/mcp").strip()

    async with Client(mcp_url, timeout=10, init_timeout=10) as mcp:
        tools = await discover_tools(mcp)
        if not tools:
            raise RuntimeError("MCP Server 没有提供工具，请检查服务端注册代码。")
        names = ", ".join(tool["function"]["name"] for tool in tools)
        print(f"[mcp client] 已连接 {mcp_url}，发现工具：{names}", flush=True)
        async with AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=60,
            max_retries=0,
        ) as llm:
            host = AgentHost(llm, mcp, model, tools)
            if args.once is not None:
                print(f"助手 > {await host.answer(args.once)}", flush=True)
                return

            print("直接输入自然语言开始对话；Ctrl+D 或 Ctrl+C 退出。", flush=True)
            # input 等待期间也让首次 Ctrl+C 立即触发退出。
            signal.signal(signal.SIGINT, signal.default_int_handler)
            while True:
                try:
                    user_text = input("你 > ")
                except EOFError:
                    break
                if not user_text.strip():
                    continue
                try:
                    print(f"助手 > {await host.answer(user_text)}", flush=True)
                except Exception as exc:
                    print(f"本轮失败：{exc}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n已退出。")
    except Exception as exc:
        print(f"启动或执行失败：{exc}", file=sys.stderr)
        sys.exit(1)
