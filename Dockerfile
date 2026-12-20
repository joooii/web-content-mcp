FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OMP_THREAD_LIMIT=1 MCP_HOST=0.0.0.0
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-kor tesseract-ocr-eng && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:cae2d12b8cdac6b62643b65915bec347e80970adc55228ca42ac1ec8909b198a --chmod=0644 https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/script/Hangul.traineddata /usr/share/tesseract-ocr/5/tessdata/Hangul.traineddata
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY render_auth.py extractor.py safe_fetch.py server.py test_render_auth.py test_extractor.py ocr_sample.png ./
USER 65534:65534
EXPOSE 8000
CMD ["python", "server.py"]
