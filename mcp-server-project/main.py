"""项目 1：只负责通过 MCP 暴露工具，不调用大模型。"""

import argparse

from fastmcp import FastMCP

mcp = FastMCP("Learning Calculator")


@mcp.tool
def add(a: float, b: float) -> float:
    """计算两个数的和。a 和 b 是需要相加的两个数。"""
    result = a + b
    print(f"[server] add(a={a}, b={b}) -> {result}", flush=True)
    return result


@mcp.tool
def multiply(a: float, b: float) -> float:
    """计算两个数的乘积。a 和 b 是需要相乘的两个数。"""
    result = a * b
    print(f"[server] multiply(a={a}, b={b}) -> {result}", flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="启动用于学习的 MCP 计算器服务器")
    parser.add_argument(
        "--port", type=int, default=8000, help="HTTP 监听端口，默认 8000"
    )
    args = parser.parse_args()
    # HTTP 路径默认是 /mcp；这里只监听本机。
    mcp.run(transport="http", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
