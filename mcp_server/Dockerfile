FROM python:3.12-slim
ENV PYTHONUTF8=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
RUN useradd -m -u 10001 mcp
USER mcp
EXPOSE 8765
CMD ["python", "server.py", "--http", "--host", "0.0.0.0", "--port", "8765"]
