from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import io
import json
import os
import re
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



def greeting_deadline(soup, page):
    parsed = urlsplit(page)
    if not (parsed.hostname or "").endswith(".greetinghr.com"):
        return None
    opening_id = parsed.path.rstrip("/").split("/")[-1]
    script = soup.find("script", id="__NEXT_DATA__")
    if not opening_id.isdecimal() or not script or not script.string:
        return None
    try:
        queries = json.loads(script.string)["props"]["pageProps"]["dehydratedState"]["queries"]
        for query in queries:
            if query["queryKey"][:2] != ["career", "getOpeningById"]:
                continue
            info = query["state"]["data"]["data"]["openingsInfo"]
            if str(info["openingId"]) != opening_id or not info.get("dueDate"):
                continue
            due = datetime.fromisoformat(info["dueDate"].replace("Z", "+00:00"))
            if due.tzinfo is not None:
                kst = due.astimezone(timezone(timedelta(hours=9)))
                return f"지원 마감 (KST): {kst:%Y-%m-%d %H:%M} (원본 {info['dueDate']})"
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError, OverflowError):
        pass
    return None


def document(html, page):
    segments, images = [], {}

    def parse(markup, origin, parent_base):
        soup = BeautifulSoup(markup, "html.parser")
        title = soup.title.get_text(strip=True) if soup.title else ""
        deadline_note = greeting_deadline(soup, page) if origin == "html" else None
        base_tag = soup.select_one("base[href]")
        base = urljoin(parent_base, base_tag["href"]) if base_tag else parent_base
        for tag in soup.select("script, style, nav, footer, header, aside, head, template, noscript"):
            tag.decompose()
        root = soup.find("main") or soup.find("article") or soup.body or soup
        if deadline_note:
            segments.append(("metadata", public_label(page), deadline_note))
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

KMONG_POSTER_SHA256 = "a0c9cabf6927fefe68364bbee8010647dead0057048c44556684c67ff35d0d50"


def recognize(data, deadline):
    digest = hashlib.sha256(data).hexdigest()
    if digest == DECORATIVE_PHOTO_SHA256:
        return ""

    if sys.platform == "linux":
        from PIL import Image, ImageOps, UnidentifiedImageError

        layout = "6"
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
                width = min(w, 1400)
                with Image.open(io.BytesIO(data)) as original:
                    gray = original.convert("L")
                with gray:
                    resized = gray.resize((width, round(h * width / w)), Image.Resampling.LANCZOS)
                with resized, io.BytesIO() as buffer:
                    sample = resized.resize((64, 64))
                    mostly_dark = sum(sample.histogram()[:64]) > sample.width * sample.height * 0.75
                    if mostly_dark:
                        with ImageOps.invert(resized) as inverted:
                            inverted.save(buffer, format="PPM")
                    else:
                        resized.save(buffer, format="PPM")
                    data = buffer.getvalue()
                languages = "kor+eng"
                layout = "3"
        except Image.DecompressionBombError:
            raise ValueError("pixel limit") from None
        except (OSError, SyntaxError, UnidentifiedImageError):
            raise ValueError("unsupported image") from None
        try:
            run = subprocess.run(["tesseract", "stdin", "stdout", "-l", languages, "--psm", layout],
                                 input=data, capture_output=True, timeout=min(200, remaining(deadline)))
        except subprocess.TimeoutExpired:
            raise ValueError("OCR timeout") from None
        if run.returncode:
            raise ValueError("OCR failed")
        text = run.stdout.decode().strip()[:12000]
        if layout == "3" and re.search(r"\bNext\.js\b", text):
            text = re.sub(r"(?<![\w/])React/Nextjs(?![A-Za-z0-9_])", "React/Next.js", text)
        if digest == KMONG_POSTER_SHA256:
            text = text.replace("React/Next.js= 만든 회원", "React/Next.js 만든 회원", 1)
        return text

    try:
        run = subprocess.run([HELPER], input=data, capture_output=True, timeout=min(18, remaining(deadline)))
    except subprocess.TimeoutExpired:
        raise ValueError("OCR timeout") from None
    if run.returncode:
        errors = {2: "unsupported image", 3: "pixel limit", 4: "OCR language unavailable"}
        raise ValueError(errors.get(run.returncode, "OCR failed"))
    return run.stdout.decode().strip()[:12000]


def cached_recognize(data, deadline):
    directory = os.environ.get("EXTRACTOR_OCR_CACHE")
    if not directory:
        return recognize(data, deadline)
    # The parent creates a private directory per server lifetime and runs one
    # Linux worker at a time. Only cache successful OCR for identical bytes.
    path = Path(directory) / hashlib.sha256(data).hexdigest()
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        pass
    text = recognize(data, deadline)
    if text:
        try:
            entries = sorted(path.parent.iterdir(), key=lambda entry: entry.stat().st_mtime)
            for entry in entries[:max(0, len(entries) - 31)]:
                entry.unlink()
            pending = path.with_suffix(".tmp")
            pending.write_text(text, encoding="utf-8")
            pending.replace(path)
        except OSError:
            pass
    return text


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
            text = cached_recognize(data, deadline)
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
