import gzip
import io
import json
from pathlib import Path
import os
import tempfile
import socket
import struct
import zlib
import threading
import time
import unittest
from unittest.mock import patch

import extractor
import safe_fetch
import server


def answer(ip):
    return (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 80))


class FetchTests(unittest.TestCase):
    def call(self):
        return safe_fetch.fetch("http://posting.example/info", ("text/html",), 32, time.monotonic()+5)

    @patch("safe_fetch.socket.getaddrinfo")
    def test_mixed_answers(self, resolve):
        resolve.return_value = [answer("1.1.1.1"), answer("127.0.0.1")]
        with self.assertRaises(ValueError):
            self.call()

    @patch("safe_fetch.socket.socket")
    @patch("safe_fetch.socket.getaddrinfo")
    def test_pinned_connection_and_checked_redirect(self, resolve, sock):
        resolve.side_effect = [[answer("1.1.1.1")], [answer("10.0.0.1")]]
        sock.return_value.makefile.return_value = io.BytesIO(
            b"HTTP/1.1 302 Found\r\nLocation: http://second.example/\r\n\r\n")
        with self.assertRaisesRegex(ValueError, "non-public"):
            self.call()
        sock.return_value.connect.assert_called_once_with(("1.1.1.1", 80))
        self.assertIn(b"Host: posting.example", sock.return_value.sendall.call_args.args[0])

    @patch("safe_fetch.socket.socket")
    @patch("safe_fetch.socket.getaddrinfo", return_value=[answer("1.1.1.1")])
    def test_body_cap_without_length(self, _, sock):
        sock.return_value.makefile.return_value = io.BytesIO(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n"+b"a"*33)
        with self.assertRaisesRegex(ValueError, "byte limit"):
            self.call()

    @patch("safe_fetch.socket.socket")
    @patch("safe_fetch.socket.getaddrinfo", return_value=[answer("1.1.1.1")])
    def test_encoded_redirect_to_mislabeled_png(self, _, sock):
        sample = Path(__file__).with_name("ocr_sample.png").read_bytes()
        sock.return_value.makefile.side_effect = [
            io.BytesIO(b"HTTP/1.1 302 Found\r\nLocation: /poster%20file\r\n\r\n"),
            io.BytesIO(b"HTTP/1.1 200 OK\r\nContent-Type: multipart/form-data\r\n"
                       b"Content-Encoding: gzip\r\n\r\n" + gzip.compress(sample))]
        data, final, _ = safe_fetch.fetch("http://posting.example/공 고?q=1+2%2F3",
                                          extractor.IMAGE_TYPES, 20000, time.monotonic()+5)
        self.assertEqual(data, sample)
        self.assertTrue(final.endswith("/poster%20file"))
        calls = sock.return_value.sendall.call_args_list
        self.assertIn(b"/%EA%B3%B5%20%EA%B3%A0?q=1+2%2F3", calls[0].args[0])
        self.assertIn(b"GET /poster%20file ", calls[1].args[0])

    @patch("safe_fetch.socket.socket")
    @patch("safe_fetch.socket.getaddrinfo", return_value=[answer("1.1.1.1")])
    def test_false_image_label(self, _, sock):
        sock.return_value.makefile.return_value = io.BytesIO(
            b"HTTP/1.1 200 OK\r\nContent-Type: image/png\r\n\r\n<html>Denied</html>")
        with self.assertRaisesRegex(ValueError, "unsupported image bytes"):
            safe_fetch.fetch("http://posting.example/i", extractor.IMAGE_TYPES, 256, time.monotonic()+5)

    def test_scheme_credentials_port(self):
        for url in ("file:///a", "ftp://host/a", "https://@host/", "https://host:22"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                safe_fetch.target(url)


class ContentTests(unittest.TestCase):
    def test_scope_frames_lazy_and_count(self):
        html = """<nav><img src="logo.png"></nav><main>Page
          <iframe srcdoc='&lt;article&gt;조건&lt;img data-srcset="detail.png 1x"&gt;&lt;/article&gt;'></iframe>
          <img src="blank.png" data-original="/poster"><img src="/poster"></main>"""
        _, parts, imgs = extractor.document(html, "https://host/news/")
        self.assertEqual([p[2] for p in parts if p[0] != "image"], ["Page", "조건"])
        self.assertEqual(list(imgs), ["https://host/news/detail.png", "https://host/poster"])
        _, _, imgs = extractor.document("".join(f"<img src='/{i}'>" for i in range(8)), "https://host")
        self.assertEqual(len(imgs), extractor.MAX_IMAGES)

    @patch("extractor.recognize", return_value="모집 Engineer")
    @patch("extractor.fetch")
    def test_provenance_partial_failure(self, get, _):
        get.side_effect = [(b"<main>Info<img src='/a?q=secret'><img src='/b'></main>", "https://host", None),
                           (b"sample", "https://host/a?q=secret", None), ValueError("HTTP 403")]
        r = extractor.extract("https://host")
        self.assertEqual(r["content"], "Info\n\n모집 Engineer")
        source = r["sources"][1]
        self.assertEqual(r["content"][source["start"]:source["end"]], "모집 Engineer")
        self.assertNotIn("secret", json.dumps(r))
        self.assertEqual(r["images"][1]["reason"], "HTTP 403")

    @patch("extractor.recognize", return_value="지원 방법\n이미지 본문\n이미지 본문")
    @patch("extractor.fetch")
    def test_document_order_and_duplicates(self, get, ocr):
        html = "<main>시작<img src='/i'><iframe srcdoc='지원 방법'></iframe><img src='/i'>끝</main>"
        get.side_effect = [(html.encode(), "https://host", None), (b"sample", "https://host/i", None)]
        result = extractor.extract("https://host")
        self.assertEqual(result["content"], "시작\n\n이미지 본문\n\n지원 방법\n\n끝")
        ocr.assert_called_once()

    def test_image_cache_uses_bytes_and_retries_failures(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, EXTRACTOR_OCR_CACHE=directory
        ), patch.object(extractor, "recognize", side_effect=[ValueError("OCR timeout"), "채용", "변경"]) as run:
            with self.assertRaisesRegex(ValueError, "OCR timeout"):
                extractor.cached_recognize(b"a", 100)
            self.assertEqual(extractor.cached_recognize(b"a", 100), "채용")
            self.assertEqual(extractor.cached_recognize(b"a", 100), "채용")
            self.assertEqual(extractor.cached_recognize(b"b", 100), "변경")
            self.assertEqual(run.call_count, 3)

    def test_greeting_due_date_uses_matching_opening_and_explicit_zone(self):
        info = {"openingId": 42, "dueDate": "2026-12-22T14:59:59Z"}
        query = {"queryKey": ["career", "getOpeningById"], "state": {"data": {"data": {"openingsInfo": info}}}}
        def parts(number):
            metadata = {"props": {"pageProps": {"dehydratedState": {"queries": [query]}}}}
            html = f'<script id="__NEXT_DATA__">{json.dumps(metadata)}</script><main>14:59</main>'
            return extractor.document(html, f"https://example.career.greetinghr.com/ko/o/{number}")[1]
        result = parts(42)
        self.assertIn("2026-12-22 23:59", result[0][2])
        self.assertEqual(result[1][2], "14:59")
        self.assertEqual(len(parts(43)), 1)
        info["dueDate"] = "2026-12-22T14:59:59"
        self.assertEqual(len(parts(42)), 1)

    def test_native_ocr(self):
        data = Path(__file__).with_name("ocr_sample.png").read_bytes()
        self.assertEqual(extractor.recognize(data, time.monotonic()+8), "채용 공고 Product Engineer")

    def test_pixel_cap_before_decode(self):
        data = bytearray(Path(__file__).with_name("ocr_sample.png").read_bytes())
        data[16:24] = struct.pack(">II", 4000, 4000)
        data[29:33] = struct.pack(">I", zlib.crc32(data[12:29]))
        with self.assertRaisesRegex(ValueError, "pixel limit"):
            extractor.recognize(data, time.monotonic()+8)

    def test_bad_image(self):
        with self.assertRaisesRegex(ValueError, "unsupported image"):
            extractor.recognize(b"not an image", time.monotonic()+8)

    @unittest.skipUnless(server.sys.platform == "linux", "Linux worker continuation")
    def test_slow_request_resumes_without_duplicate_worker(self):
        finish = threading.Event()
        with patch.object(server, "CALL_WAIT", 0), patch.object(
            server, "run_worker", side_effect=lambda url: finish.wait(5) and '{"success":true}'
        ) as worker:
            url = "https://posting.example/slow"
            try:
                for _ in range(2):
                    self.assertEqual(json.loads(server.extract_webpage(url))["status"], "processing")
                busy = json.loads(server.extract_webpage("https://posting.example/other"))
                self.assertEqual(busy["error"], "server busy")
            finally:
                finish.set()
            with patch.object(server, "CALL_WAIT", 5):
                self.assertTrue(json.loads(server.extract_webpage(url))["success"])
            worker.assert_called_once_with(url)

    def test_tool_string(self):
        self.assertFalse(json.loads(server.extract_webpage("file:///"))["success"])
