# 项目 1：FastMCP Server

这是第一阶段的 MCP 服务端，使用 Python 3.13、uv 和 FastMCP 4.2.6。
它通过 `http://127.0.0.1:8000/mcp` 暴露 `add` 和 `multiply` 两个工具。

完整运行步骤和代码阅读顺序统一写在 [项目 2 的说明](../agent/README.md)，从其中的“阶段 1”开始依次执行。

本项目的精读范围是 `main.py:8–24`（注册工具）和 `main.py:27–36`（启动 HTTP 服务）。
`pyproject.toml:1–9`、`.python-version:1` 只需略看；跳过自动生成的 `uv.lock` 和 `.venv/`。

在该目录执行以下命令可按锁文件安装依赖，随后启动服务器：

```bash
uv sync --locked
uv run --locked python main.py
```

`--locked` 要求项目配置与锁文件一致；HTTP 默认端口为 `8000`，路径为 `/mcp`。
看到 Uvicorn 的监听日志后保留此终端；按 Ctrl+C 停止。
