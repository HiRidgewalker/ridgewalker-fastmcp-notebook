"""自动验收：真实 MCP HTTP Server + 本地模拟 Chat Completions 服务，无需密钥。"""

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
SERVER_PROJECT = PROJECT.parent / "mcp-server-project"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def tool_call(name: str, arguments: str, call_id: str) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def tool_message(*calls: dict) -> dict:
    return {"role": "assistant", "content": None, "tool_calls": list(calls)}


@contextmanager
def mock_model(replies: list[dict]):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append({"path": self.path, **payload})
            index = len(requests) - 1
            if index >= len(replies):
                self.send_error(500, "Unexpected extra model request")
                return
            message = replies[index]
            body = json.dumps(
                {
                    "id": f"chatcmpl-local-{index}",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "local-test-model",
                    "choices": [
                        {
                            "index": 0,
                            "message": message,
                            "finish_reason": "tool_calls"
                            if message.get("tool_calls")
                            else "stop",
                        }
                    ],
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # 使用服务端自己的 uv 虚拟环境，验证两个项目确实能够独立运行。
        server_python = (
            SERVER_PROJECT
            / ".venv"
            / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        if not server_python.exists():
            raise RuntimeError("请先在 mcp-server-project 中执行 uv sync --locked。")
        port = free_port()
        cls.mcp_url = f"http://127.0.0.1:{port}/mcp"
        cls.server_log = tempfile.TemporaryFile(mode="w+")
        cls.server_process = subprocess.Popen(
            [str(server_python), str(SERVER_PROJECT / "main.py"), "--port", str(port)],
            cwd=SERVER_PROJECT,
            stdout=cls.server_log,
            stderr=subprocess.STDOUT,
        )
        cls.addClassCleanup(cls.stop_server)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if cls.server_process.poll() is not None:
                cls.server_log.seek(0)
                raise RuntimeError(cls.server_log.read())
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("测试 MCP Server 未在 15 秒内启动。")

    @classmethod
    def stop_server(cls) -> None:
        cls.server_process.terminate()
        try:
            cls.server_process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.server_process.kill()
            cls.server_process.wait(timeout=5)
        cls.server_log.close()

    def run_agent(self, base_url: str, prompt: str | None = "请计算 (12 + 30) × 2。"):
        env = {
            **os.environ,
            "OPENAI_BASE_URL": base_url,
            "OPENAI_API_KEY": "local-test-key",
            "OPENAI_MODEL": "local-test-model",
            "MCP_SERVER_URL": self.mcp_url,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }
        command = [sys.executable, str(PROJECT / "main.py")]
        if prompt is not None:
            command.extend(["--once", prompt])
        return subprocess.run(
            command,
            input=None if prompt is not None else "你好\n我刚才说了什么\n",
            capture_output=True,
            text=True,
            timeout=30,
            cwd=PROJECT,
            env=env,
        )

    def test_mcp_without_model(self) -> None:
        result = subprocess.run(
            [sys.executable, str(PROJECT / "check_mcp.py")],
            capture_output=True,
            text=True,
            timeout=20,
            env={**os.environ, "MCP_SERVER_URL": self.mcp_url},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("MCP 检查通过", result.stdout)

    def test_chained_tool_calls(self) -> None:
        replies = [
            tool_message(tool_call("add", '{"a":12,"b":30}', "call_add")),
            tool_message(tool_call("multiply", '{"a":42,"b":2}', "call_multiply")),
            {"role": "assistant", "content": "先相加得到 42，再乘以 2，结果是 84。"},
        ]
        with mock_model(replies) as (url, requests):
            result = self.run_agent(url)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("结果是 84", result.stdout)
        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[0]["path"], "/v1/chat/completions")
        tools = {
            tool["function"]["name"]: tool["function"] for tool in requests[0]["tools"]
        }
        self.assertEqual(set(tools), {"add", "multiply"})
        self.assertEqual(
            tools["add"]["parameters"]["properties"]["a"]["type"], "number"
        )
        history = requests[2]["messages"]
        self.assertEqual(
            [m["role"] for m in history],
            ["system", "user", "assistant", "tool", "assistant", "tool"],
        )
        self.assertEqual(history[3]["tool_call_id"], "call_add")
        self.assertEqual(json.loads(history[3]["content"]), 42)
        self.assertEqual(history[5]["tool_call_id"], "call_multiply")
        self.assertEqual(json.loads(history[5]["content"]), 84)

    def test_multiple_calls_in_one_response(self) -> None:
        replies = [
            tool_message(
                tool_call("add", '{"a":12,"b":30}', "call_1"),
                tool_call("multiply", '{"a":6,"b":7}', "call_2"),
            ),
            {"role": "assistant", "content": "两次计算的结果都是 42。"},
        ]
        with mock_model(replies) as (url, requests):
            result = self.run_agent(url, "分别计算 12 + 30 和 6 × 7。")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [m["tool_call_id"] for m in requests[1]["messages"][-2:]],
            ["call_1", "call_2"],
        )

    def test_tool_errors_are_returned_to_model(self) -> None:
        cases = [
            ("add", "{broken"),
            ("add", "[]"),
            ("add", '{"a":"oops","b":2}'),
            ("missing_tool", "{}"),
        ]
        for name, arguments in cases:
            with self.subTest(name=name, arguments=arguments):
                replies = [
                    tool_message(tool_call(name, arguments, "call_error")),
                    tool_message(tool_call("add", '{"a":12,"b":30}', "call_fixed")),
                    {"role": "assistant", "content": "修正参数后得到 42。"},
                ]
                with mock_model(replies) as (url, requests):
                    result = self.run_agent(url)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(
                    "error", json.loads(requests[1]["messages"][-1]["content"])
                )
                self.assertEqual(json.loads(requests[2]["messages"][-1]["content"]), 42)

    def test_interactive_history(self) -> None:
        replies = [
            {"role": "assistant", "content": "你好！"},
            {"role": "assistant", "content": "你刚才说了：你好。"},
        ]
        with mock_model(replies) as (url, requests):
            result = self.run_agent(url, prompt=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [m["role"] for m in requests[1]["messages"]],
            ["system", "user", "assistant", "user"],
        )
        self.assertEqual(requests[1]["messages"][1]["content"], "你好")

    def test_round_limit(self) -> None:
        replies = [
            tool_message(tool_call("add", '{"a":1,"b":2}', f"call_{i}"))
            for i in range(8)
        ]
        with mock_model(replies) as (url, requests):
            result = self.run_agent(url)
        self.assertEqual(result.returncode, 1)
        self.assertIn("8 次模型请求上限", result.stderr)
        self.assertEqual(len(requests), 8)

    @unittest.skipIf(os.name == "nt", "SIGINT 交互退出验证使用 POSIX 信号")
    def test_ctrl_c_while_waiting_for_input(self) -> None:
        with mock_model([]) as (url, requests):
            process = subprocess.Popen(
                [sys.executable, str(PROJECT / "main.py")],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env={
                    **os.environ,
                    "OPENAI_BASE_URL": url,
                    "OPENAI_API_KEY": "local-test-key",
                    "OPENAI_MODEL": "local-test-model",
                    "MCP_SERVER_URL": self.mcp_url,
                },
            )
            watchdog = threading.Timer(10, process.kill)
            watchdog.start()
            try:
                output = ""
                while "直接输入自然语言" not in output:
                    line = process.stdout.readline()
                    self.assertTrue(line, output)
                    output += line
                process.send_signal(signal.SIGINT)
                process.wait(timeout=5)
                output += process.stdout.read()
                self.assertEqual(process.returncode, 0, output)
                self.assertIn("已退出", output)
                self.assertEqual(requests, [])
            finally:
                watchdog.cancel()
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                process.stdin.close()
                process.stdout.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
