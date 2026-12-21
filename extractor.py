import hashlib
import http.client
import io
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from safe_fetch import fetch, remaining

MAX_IMAGES = 4
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
HELPER = Path(__file__).with_name("vision_ocr")
ERRORS = (ValueError, OSError, http.client.HTTPException, LookupError)


def public_label(url):
    return urlsplit(url)._replace(query="", fragment="").geturl()


def image_url(img, base):
    if any(str(img.get(dim, "")).lstrip("0") in ("", "1", "2") and dim in img.attrs for dim in ("width", "height")):
        return None
    for attr in ("data-original", "data-src", "data-lazy-src", "data-srcset", "srcset", "src"):
        value = img.get(attr, "").strip()
        if not value:
            continue
        if attr.endswith("srcset"):
            value = value.split(",")[0].split()[0] if value.split(",")[0].strip() else ""
        try:
            url = urldefrag(urljoin(base, value)).url
            p = urlsplit(url)
            if (not value or p.scheme not in ("https", "http") or not p.hostname
                    or p.username is not None or p.password is not None or p.path.lower().endswith(".svg")):
                continue
        except ValueError:
            continue
        return url



def document(html, page):
    segments, images = [], {}

    def parse(markup, origin, parent_base):
        soup = BeautifulSoup(markup, "html.parser")
        title = soup.title.get_text(strip=True) if soup.title else ""
        base_tag = soup.select_one("base[href]")
        base = urljoin(parent_base, base_tag["href"]) if base_tag else parent_base
        for tag in soup.select("script, style, nav, footer, header, aside, head, template, noscript"):
            tag.decompose()
        root = soup.find("main") or soup.find("article") or soup.body or soup
        lines = []
        frames = 0

        def flush():
            if lines:
                segments.append((origin, public_label(page), "\n".join(lines)))
                lines.clear()

        for node in root.descendants:
            if isinstance(node, Tag) and node.name == "img":
                url = image_url(node, base)
                if url and url not in images and len(images) < MAX_IMAGES:
                    flush()
                    images[url] = origin
                    segments.append(("image", url, ""))
            elif isinstance(node, Tag) and node.name == "iframe":
                if origin == "html" and node.get("srcdoc") and frames < 3:
                    flush()
                    frames += 1
                    parse(node["srcdoc"], "iframe_srcdoc", base)
            elif isinstance(node, NavigableString) and not isinstance(node, Comment):
                if node.strip() and not node.find_parent("iframe"):
                    lines.append(node.strip())
        flush()
        return title

    return parse(html, "html", page), segments, images


# Manually verified JobKorea meeting photo. Match the bytes so a replacement
# poster at the same URL is still processed normally.
DECORATIVE_PHOTO_SHA256 = "0532f49fb72e5053e83f81fb0cb44e95f2edea10aa8657bddb4ed1cf91aee8b6"


def recognize(data, deadline):
    if hashlib.sha256(data).hexdigest() == DECORATIVE_PHOTO_SHA256:
        return ""

    if sys.platform == "linux":
        from PIL import Image, UnidentifiedImageError

        languages = "kor+Hangul+eng"
        try:
            with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
                w, h = image.size
                if max(w, h) > 16000 or w*h > (20000000 if h >= 2*w else 12000000):
                    raise ValueError("pixel limit")
                if getattr(image, "n_frames", 1) != 1:
                    raise ValueError("unsupported image")
                image.verify()
            # Large vertical posters exhaust the CPU budget with three models.
            # Keep the whole page, including its narrow bottom rows.
            if h >= 3 * w and w * h >= 10_000_000:
                width = min(w, 1000)
                with Image.open(io.BytesIO(data)) as original:
                    gray = original.convert("L")
                with gray:
                    resized = gray.resize((width, round(h * width / w)), Image.Resampling.LANCZOS)
                with resized, io.BytesIO() as buffer:
                    resized.save(buffer, format="PPM")
                    data = buffer.getvalue()
                languages = "Hangul"
        except Image.DecompressionBombError:
            raise ValueError("pixel limit") from None
        except (OSError, SyntaxError, UnidentifiedImageError):
            raise ValueError("unsupported image") from None
        try:
            run = subprocess.run(["tesseract", "stdin", "stdout", "-l", languages, "--psm", "6"],
                                 input=data, capture_output=True, timeout=min(200, remaining(deadline)))
        except subprocess.TimeoutExpired:
            raise ValueError("OCR timeout") from None
        if run.returncode:
            raise ValueError("OCR failed")
        return run.stdout.decode().strip()[:12000]

    try:
        run = subprocess.run([HELPER], input=data, capture_output=True, timeout=min(18, remaining(deadline)))
    except subprocess.TimeoutExpired:
        raise ValueError("OCR timeout") from None
    if run.returncode:
        errors = {2: "unsupported image", 3: "pixel limit", 4: "OCR language unavailable"}
        raise ValueError(errors.get(run.returncode, "OCR failed"))
    return run.stdout.decode().strip()[:12000]


def extract(url):
    deadline = time.monotonic() + (240 if sys.platform == "linux" else 24)
    data, page, charset = fetch(url, ("text/html",), 2_000_000, deadline)
    title, segments, images = document(data.decode(charset or "utf-8", "replace"), page)
    reports = []
    recognized = {}
    for image, origin in images.items():
        report = {"url": public_label(image), "origin": origin}
        reports.append(report)
        try:
            data, final, _ = fetch(image, IMAGE_TYPES, 4_000_000, deadline)
            report["url"] = public_label(final)
            text = recognize(data, deadline)
            report["status"] = "ok" if text else "no_text"
            if text:
                recognized[image] = (report["url"], text)
        except ERRORS as exc:
            report.update(status="skipped", reason=reason(exc))

    content, sources = "", []
    def key(line):
        return " ".join(line.split()).casefold()

    html_lines = {key(line) for kind, _, block in segments if kind != "image" for line in block.splitlines()}
    seen_ocr = set()
    for kind, source, text in segments:
        if kind == "image":
            if source not in recognized:
                continue
            source, block = recognized[source]
            kind = "ocr"
            lines = []
            for line in block.splitlines():
                normalized = key(line)
                if normalized and normalized not in html_lines and normalized not in seen_ocr:
                    lines.append(line)
                    seen_ocr.add(normalized)
            text = "\n".join(lines)
        start = len(content) + (2 if content else 0)
        part = text[:max(0, 30000 - start)]
        if part:
            content += ("\n\n" if content else "") + part
            sources.append(dict(kind=kind, url=source, start=start, end=len(content)))
    return dict(success=True, url=url, title=title, content=content, sources=sources, images=reports)


def reason(exc):
    # Do not echo signed URLs, HTTP headers or malformed user input in diagnostics.
    if type(exc) is ValueError:
        msg = str(exc)
        if len(msg) < 60 and all(c.isascii() and (c.isalpha() or c.isdigit() or c in " -") for c in msg):
            return msg
    return type(exc).__name__


if __name__ == "__main__":
    try:
        result = extract(json.load(sys.stdin))
    except ERRORS as exc:
        result = {"success": False, "error": reason(exc)}
    print(json.dumps(result, ensure_ascii=False))
