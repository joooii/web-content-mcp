"""Public IPv4 HTTP transport. DNS answers never reach the socket as hostnames."""
import http.client
import ipaddress
import socket
import ssl
import time
import zlib
from urllib.parse import quote, urljoin, urlsplit

import certifi


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("request deadline exceeded")
    return seconds


def target(url):
    if len(url) > 8192 or any(ord(c) < 32 or ord(c) == 127 or c == "\\" for c in url):
        raise ValueError("invalid URL")
    p = urlsplit(url)
    if (p.scheme not in ("http", "https") or not p.hostname or p.username is not None
            or p.password is not None or p.port not in (None, 80, 443)):
        raise ValueError("unsupported URL or port")
    host = p.hostname.encode("idna").decode("ascii")
    port = p.port or (443 if p.scheme == "https" else 80)
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    v4 = []
    for family, _, _, _, address in answers:
        ip = ipaddress.ip_address(address[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise ValueError("non-public DNS answer")
        if family == socket.AF_INET:
            # Python 3.10 classifies parts of these special-purpose blocks as global.
            if any(ip in net for net in SPECIAL):
                raise ValueError("special-purpose address")
            v4.append(str(ip))
    if not v4:
        raise ValueError("public IPv4 address required")
    return p, host, port, v4[0]


SPECIAL = tuple(map(ipaddress.ip_network, ("192.0.0.0/24", "192.88.99.0/24")))


def image_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def fetch(url, types, limit, deadline):
    for hop in range(4):
        remaining(deadline)
        p, host, port, ip = target(url)
        connection_type = http.client.HTTPSConnection if p.scheme == "https" else http.client.HTTPConnection
        conn = connection_type(host, port)
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            conn.sock = sock
            sock.settimeout(min(6, remaining(deadline)))
            sock.connect((ip, port))
            if p.scheme == "https":
                ctx = ssl.create_default_context(cafile=certifi.where())
                conn.sock = ctx.wrap_socket(sock, server_hostname=host)
            path = quote(p.path or "/", safe="/%:@!$&'()*+,;=-._~")
            if p.query:
                path += "?" + quote(p.query, safe="/?%:@!$&'()*+,;=-._~")
            conn.request("GET", path, headers={"Accept-Encoding": "identity", "Accept": ", ".join(types)})
            with conn.getresponse() as r:
                if r.status in (301, 302, 303, 307, 308):
                    if hop == 3 or not r.getheader("Location"):
                        raise ValueError("invalid or excessive redirects")
                    url = urljoin(url, r.getheader("Location"))
                    continue
                if r.status != 200:
                    raise ValueError(f"HTTP {r.status}")
                is_image = types[0].startswith("image/")
                if not is_image and r.headers.get_content_type() not in types:
                    raise ValueError("unsupported page type")
                encoding = r.getheader("Content-Encoding", "identity").strip().lower()
                if encoding not in ("identity", "gzip", "deflate"):
                    raise ValueError("unsupported content encoding")
                length = r.getheader("Content-Length")
                if length and not 0 <= int(length) <= limit:
                    raise ValueError("response exceeds byte limit")
                data = bytearray()
                while len(data) <= limit:
                    remaining(deadline)
                    chunk = r.read1(min(65536, limit + 1 - len(data)))
                    if not chunk:
                        if encoding != "identity":
                            try:
                                decoder = zlib.decompressobj(31 if encoding == "gzip" else 15)
                                data = decoder.decompress(data, limit + 1)
                            except zlib.error:
                                raise ValueError("invalid compressed response") from None
                            if len(data) > limit or not decoder.eof or decoder.unused_data:
                                raise ValueError("invalid or oversized compressed response")
                        if is_image and not image_type(data):
                            raise ValueError("unsupported image bytes")
                        return bytes(data), url, r.headers.get_content_charset()
                    data.extend(chunk)
                raise ValueError("response exceeds byte limit")
        finally:
            conn.close()
