import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading

from mcp.server.mcpserver import MCPServer

from render_auth import auth_options

mcp = MCPServer("Web Content Extractor", **auth_options())
slots = threading.BoundedSemaphore(1 if sys.platform == "linux" else 2)


@mcp.tool()
def test_connection(url: str) -> str:
    """MCP 서버 연결을 테스트합니다."""
    return f"연결 성공! 전달받은 URL: {url}"


@mcp.tool()
def extract_webpage(url: str) -> str:
    """웹페이지의 본문, 인라인 프레임 및 본문 이미지의 한영 OCR을 출처와 함께 추출합니다."""
    if len(url) > 8192 or not slots.acquire(blocking=False):
        return json.dumps({"success": False, "error": "URL too long or server busy"})
    try:
        with subprocess.Popen(
            [sys.executable, Path(__file__).with_name("extractor.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", start_new_session=True,
        ) as worker:
            try:
                output, _ = worker.communicate(json.dumps(url), timeout=66 if sys.platform == "linux" else 30)
            except subprocess.TimeoutExpired:
                os.killpg(worker.pid, signal.SIGKILL)
                worker.communicate()
                return json.dumps({"success": False, "error": "request timeout"})
            if worker.returncode == 0:
                return output.strip()
    except OSError:
        pass
    finally:
        slots.release()
    return json.dumps({"success": False, "error": "extraction worker failed"})


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host=os.getenv("MCP_HOST", "127.0.0.1"),
            port=int(os.getenv("PORT", "8000")), stateless_http=bool(os.getenv("RENDER")))
