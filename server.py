from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

from mcp.server.mcpserver import MCPServer

from render_auth import auth_options

mcp = MCPServer("Web Content Extractor", **auth_options())
ocr_cache = tempfile.TemporaryDirectory(prefix="web-content-ocr-") if sys.platform == "linux" else None
slots = threading.BoundedSemaphore(1 if sys.platform == "linux" else 2)


@mcp.tool()
def test_connection(url: str) -> str:
    """MCP 서버 연결을 테스트합니다."""
    return f"연결 성공! 전달받은 URL: {url}"


def run_worker(url):
    try:
        with subprocess.Popen(
            [sys.executable, Path(__file__).with_name("extractor.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, "EXTRACTOR_OCR_CACHE": ocr_cache.name} if ocr_cache else None,
            text=True, encoding="utf-8", start_new_session=True,
        ) as worker:
            try:
                output, _ = worker.communicate(json.dumps(url), timeout=246 if sys.platform == "linux" else 30)
            except subprocess.TimeoutExpired:
                os.killpg(worker.pid, signal.SIGKILL)
                worker.communicate()
                return json.dumps({"success": False, "error": "request timeout"})
            if worker.returncode == 0:
                return output.strip()
    except OSError:
        pass
    return json.dumps({"success": False, "error": "extraction worker failed"})


# Keep one Linux worker active, with bounded, short-lived results for retries.
pool = ThreadPoolExecutor(max_workers=1)
jobs = {}
jobs_lock = threading.Lock()
CALL_WAIT = 25


@mcp.tool()
def extract_webpage(url: str) -> str:
    """웹페이지 본문과 이미지 OCR을 추출합니다. status가 processing이면 같은 URL로 이 도구를 다시 호출해 최종 결과를 받으세요."""
    if len(url) > 8192:
        return json.dumps({"success": False, "error": "URL too long"})
    if sys.platform != "linux":
        if not slots.acquire(blocking=False):
            return json.dumps({"success": False, "error": "server busy"})
        try:
            return run_worker(url)
        finally:
            slots.release()

    with jobs_lock:
        now = time.monotonic()
        for key, (started, future) in list(jobs.items()):
            if future.done() and now - started > 600:
                del jobs[key]
        if url in jobs:
            _, future = jobs[url]
        else:
            if any(not job.done() for _, job in jobs.values()):
                return json.dumps({"success": False, "error": "server busy"})
            if len(jobs) >= 4:
                del jobs[next(iter(jobs))]
            future = pool.submit(run_worker, url)
            jobs[url] = (now, future)

    try:
        result = future.result(timeout=CALL_WAIT)
    except FutureTimeout:
        return json.dumps({"status": "processing", "next": "Call extract_webpage again with the same URL."})
    with jobs_lock:
        if url in jobs and jobs[url][1] is future:
            del jobs[url]
    return result


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host=os.getenv("MCP_HOST", "127.0.0.1"),
            port=int(os.getenv("PORT", "8000")), stateless_http=bool(os.getenv("RENDER")))
