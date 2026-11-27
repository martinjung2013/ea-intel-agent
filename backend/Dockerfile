FROM python:3.12-slim

ENV PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
WORKDIR /app

COPY requirements.txt .
# Playwright 드라이버(node)는 libatomic1 필요 — slim 이미지에 없음
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --default-timeout=120 --retries 10 -r requirements.txt \
 && python -m playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

COPY app ./app
RUN useradd -m -u 10001 appuser && mkdir -p /data/exports && chown -R appuser /app /data /ms-playwright
USER appuser

EXPOSE 8000
# 기본은 API. 워커는 compose에서 command 오버라이드: python -m app.worker
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
