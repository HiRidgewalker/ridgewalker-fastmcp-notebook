# 第一阶段：用 FastMCP 跑通 Server → Client → Agent

本目录是项目 2，包含 MCP Client、MCP Host 和命令行入口；相邻的 `../mcp-server-project/` 是项目 1。
第一阶段只使用 Tools：让模型通过 MCP Server 计算 `(12 + 30) × 2`，完整观察工具发现、参数传递、服务器执行和模型回答。
Resources、Prompts、MCP Apps、流式输出和并发调度放在后续阶段。

## 已固定的环境与分工

两个项目分别通过 `uv init --no-workspace --python 3.13` 初始化，各自拥有 `pyproject.toml`、`uv.lock`、`.python-version` 和 `.venv/`。迁移后仍按两个独立的 uv 项目运行。
Python 约束是 `>=3.13,<3.14`，本次验证使用 Python 3.13.12、FastMCP 4.2.6、OpenAI Python SDK 3.60.0。
后续统一执行 `uv sync --locked`、`uv run --locked`，继续使用本次验证的依赖版本。

| 位置                            | 角色                    | 负责的工作                                               |
| ------------------------------- | ----------------------- | -------------------------------------------------------- |
| `../mcp-server-project/main.py` | MCP Server              | 定义 `add`、`multiply` 并监听本机 HTTP                   |
| `mcp_client.py`                 | Client 侧适配代码       | 通过 FastMCP Client 发现、调用工具，并转换工具定义与结果 |
| `host.py`                       | MCP Host 的核心调度逻辑 | 管理历史，调用模型，执行工具循环，回传工具结果           |
| `main.py`                       | 应用入口                | 加载配置，创建两个客户端，组装 Host，接收命令行输入      |

```mermaid
flowchart LR
    U[命令行用户] <--> H
    subgraph Agent[项目 2：Agent 应用 / MCP Host]
        H[host.py：对话和工具循环] <--> C[mcp_client.py：MCP 适配]
    end
    H <-->|Chat Completions HTTP| L[兼容工具调用的大模型服务]
    C <-->|MCP over HTTP| S[项目 1：FastMCP Server]
    S --> T[add / multiply]
```

这里有两个不同的客户端：`AsyncOpenAI` 负责访问模型，`fastmcp.Client` 负责访问 MCP Server。模型 API 和 MCP Server 是两个独立端点。

## 阶段 1：在终端 A 启动 MCP Server

```bash
cd /home/hiyoungman/CodeProject/RidgewalkerWebServiceProject/ridgewalker-fastmcp-notebook/mcp-server-project
uv sync --locked
uv run --locked python main.py
```

`uv sync --locked` 按本项目的锁文件安装依赖到本项目 `.venv/`。
服务器通过 Streamable HTTP 监听 `127.0.0.1:8000`，MCP 入口为 `http://127.0.0.1:8000/mcp`。
验收标志：看到 Uvicorn 的监听日志，进程持续运行。保留终端 A，让终端 B 连接它。

## 阶段 2：在终端 B 单独核对 MCP Client

```bash
cd /home/hiyoungman/CodeProject/RidgewalkerWebServiceProject/ridgewalker-fastmcp-notebook/agent
uv sync --locked
uv run --locked python check_mcp.py
```

这一步完全不请求模型，也不需要 API Key。脚本会调用 `list_tools()`，打印转换后的 Chat Completions 工具定义，再通过 `call_tool()` 连续调用两个工具。

预期输出末尾为：

```text
add(12, 30) = 42.0
multiply(42, 2) = 84.0
MCP 检查通过：连接、发现、参数转换、两次工具调用均成功。
```

终端 A 同时出现 `[server] add(...)` 和 `[server] multiply(...)` 日志。
这能确认工具实际执行在 Server 进程，Client 没有在本地导入并调用那两个 Python 函数。

## 阶段 3：填写已经准备好的 .env

编辑本目录的 `.env:1–7`，只需要填写自己的模型服务配置；文件已经创建，并被 `.gitignore:4` 忽略。
`.env.example` 保存可追踪的配置示例。

| 变量              | 填写内容                         | 原理与核对标准                                                         |
| ----------------- | -------------------------------- | ---------------------------------------------------------------------- |
| `OPENAI_BASE_URL` | 服务商提供的 API 根地址          | SDK 会追加 `/chat/completions`；通常以 `/v1` 结尾，按服务商文档填写    |
| `OPENAI_MODEL`    | 服务商提供的模型 ID              | 必须支持 Chat Completions 的 `tools`、`tool_calls` 和 `role=tool` 消息 |
| `OPENAI_API_KEY`  | 对应模型服务的 API Key           | 示例值 `replace-with-...` 必须替换，启动时会检查                       |
| `MCP_SERVER_URL`  | 保持 `http://127.0.0.1:8000/mcp` | 这指向终端 A，与模型服务地址无关                                       |

`main.py:30` 固定加载与入口脚本同目录的 `.env`，已有 shell 环境变量优先。
Chat Completions 兼容与工具调用兼容需要同时具备；仅支持普通聊天的模型无法完成本项目的工具流程。

## 阶段 4：执行一次完整 Agent 工具循环

在终端 B 执行：

```bash
uv run --locked python main.py --once "请先调用 add 计算 12 + 30，拿到结果后调用 multiply 将结果乘以 2，最后用中文告诉我答案。"
```

`--once` 表示只处理这一条自然语言输入，完成后退出。
模型请求里携带的是从 MCP Server 自动发现的工具定义，Host 没有为加法、乘法编写特殊分支。

正常情况下能观察到以下过程；发现顺序、模型措辞和请求次数可能不同：

```text
[mcp client] 已连接 http://127.0.0.1:8000/mcp，发现工具：add, multiply
[host] 第 1 次请求模型
[mcp client] 调用 add，参数：{'a': 12, 'b': 30}
[mcp client] 结果：42.0
[host] 第 2 次请求模型
[mcp client] 调用 multiply，参数：{'a': 42, 'b': 2}
[mcp client] 结果：84.0
[host] 第 3 次请求模型
助手 > 先相加得到 42，再乘以 2，最终结果是 84。
```

验收标志：终端 B 的日志包含两次 MCP 工具调用，终端 A 有对应执行日志，最终答案为 `84`。
只看到模型直接说出 `84`，但缺少工具日志，不满足本阶段验收标准。

## 阶段 5：进行普通命令行连续对话

```bash
uv run --locked python main.py
```

在 `你 >` 提示符后依次输入：

```text
请通过工具计算 7 + 8。
再把上一步的结果乘以 3，请使用工具。
```

第一次结果为 `15`，第二次为 `45`；第二次能使用上一步结果，是因为 Host 保留了当前进程的对话历史。
普通聊天也直接输入自然语言，程序没有斜杠命令。按 Ctrl+D 或 Ctrl+C 退出 Agent，再在终端 A 按 Ctrl+C 停止 Server。
本阶段不把历史保存到磁盘，重新启动后从新对话开始。

## 阶段 6：运行自动验收

仍在终端 B 的 `agent/` 目录执行：

```bash
uv run --locked python verify_flow.py
```

验收脚本自动用项目 1 的 `.venv` 启动真实 MCP HTTP Server，并启动本地模拟 Chat Completions HTTP 接口；临时端口由系统分配，结束后自动关闭两个服务。
它使用真实 OpenAI SDK 发送 HTTP 请求，但模拟模型的回复是预先写好的，因此无需真实 API Key，也不会访问或消耗真实模型服务。

共验证 7 组场景：独立 MCP 检查、两步依赖计算、一次回复包含多个工具调用、错误参数与未知工具的回传及修正、连续对话历史、8 次模型请求上限、等待输入时 Ctrl+C 退出。
成功输出包含 `Ran 7 tests` 和 `OK`。这证明应用与协议流程连通；真实模型能否正确选用工具，需要用阶段 4 的真实服务再核对。

## 唯一的代码阅读顺序

按以下顺序阅读，每一步都给出了需要核对的结论：

| 顺序 | 精读范围                                            | 对照位置与明确结论                                                                                                                                 |
| ---- | --------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1    | `../mcp-server-project/main.py:8–24`，随后 `:27–36` | `@mcp.tool` 注册函数；函数名变成工具名，docstring 变成描述，`a`、`b` 的类型标注变成参数 Schema；`mcp.run()` 暴露 HTTP 入口                         |
| 2    | `mcp_client.py:9–22`                                | `list_tools()` 取得服务器上的工具定义；`tool.input_schema` 原样放进模型工具定义的 `function.parameters`，这是 MCP 与模型 API 之间的格式适配        |
| 3    | `mcp_client.py:25–31`，随后 `check_mcp.py:15–27`    | `call_tool()` 发出 MCP 请求，服务器执行后返回结果；阶段 2 的 `42` 和 `84` 是直接的验证结果                                                         |
| 4    | `host.py:12–36`，随后 `:38–58`                      | Host 保存系统消息与历史，每轮调用 Chat Completions；模型不再请求工具时，保存最终文本并结束本轮                                                     |
| 5    | `host.py:60–94`，随后 `:96`                         | 先保存模型的 `assistant.tool_calls`，再执行工具，写入 `role=tool`、匹配的 `tool_call_id` 和结果文本；下一轮模型才能知道工具执行结果；请求最多 8 次 |
| 6    | `main.py:18–51`，随后 `:53–76`                      | 从 `.env` 读取模型配置，通过 `async with` 管理两个客户端，自动发现工具，再组装 Host 和输入循环                                                     |

略看 `../mcp-server-project/pyproject.toml:1–9`、`agent/pyproject.toml:1–11`、两个项目的 `.python-version:1` 以及 `agent/.env.example:1–7`，只确认 Python、依赖和配置字段。
第一阶段跳过 `agent/verify_flow.py:1–273` 的测试实现、两个自动生成的 `uv.lock` 和两个 `.venv/` 内的第三方库源码；执行验收命令即可。
不需要阅读仓库中其他深度学习项目文件。

## 常见现象与确定的处理方式

| 现象                     | 具体核对步骤                                                                | 原因与处理结论                                                       |
| ------------------------ | --------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| 提示配置缺失或仍是示例值 | 对照 `.env:2–6` 与 `main.py:18–22`                                          | 替换真实的三项模型配置；启动程序前设置的同名 shell 变量会覆盖 `.env` |
| MCP 连接失败             | 按阶段 1 启动 Server，再重跑阶段 2 的 `uv run --locked python check_mcp.py` | 模型服务尚未参与；先让 `http://127.0.0.1:8000/mcp` 可以连接          |
| 模型返回 HTTP 401 / 403  | 对照 `.env` 的根地址、模型 ID 和 Key，确认它们属于同一服务及账户            | 模型服务拒绝了认证或模型访问权限，需要修正这三项配置                 |
| 模型返回 404             | 检查根地址是否错误包含 `/chat/completions`，或模型 ID 是否存在              | SDK 已经追加请求路径，按服务商给出的根地址和模型 ID 修正             |
| 模型能聊天但拒绝 `tools` | 核对模型服务官方的 function/tool calling 支持说明                           | 当前模型或端点缺少工具调用支持，无法完成本阶段工具流程               |
| 工具参数错误             | 查看 `[mcp client] 工具错误`，对照 `host.py:75–94`                          | 错误会作为工具结果交给模型修正；仍无法完成时会被 8 次请求上限停止    |

## 官方依据

- [FastMCP：运行 Server](https://gofastmcp.com/docs/deployment/running-server)
- [FastMCP：工具定义](https://gofastmcp.com/docs/servers/tools)
- [FastMCP Client：应用负责对话循环](https://gofastmcp.com/docs/clients/client#ai-agents-and-chat-applications)
- [FastMCP Client：发现与调用工具](https://gofastmcp.com/docs/clients/tools)
- [OpenAI Python SDK](https://github.com/openai/openai-python)

FastMCP 在线文档跟随 `main` 分支；本例按上文的已安装版本和两个 `uv.lock` 验证，使用的是 MCP 类型对象的 `input_schema` 字段。
