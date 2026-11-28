# 소스 준비 단계: BUILD_PROFILE=prod면 주석·docstring을 제거하고 동등성을 검증한다(DEC-43). dev·stg는 원본 그대로
FROM python:3.12-slim AS source
ARG BUILD_PROFILE=dev
COPY server.py entra_auth.py /src/srv/
COPY --from=tools strip_comments.py /tools/strip_comments.py
RUN if [ "$BUILD_PROFILE" = "prod" ]; then python /tools/strip_comments.py /src/srv /out/srv;     else mkdir -p /out && cp -r /src/srv /out/srv; fi

FROM python:3.12-slim
ARG BUILD_PROFILE=dev
ARG GIT_COMMIT=unknown
LABEL org.opencontainers.image.revision=$GIT_COMMIT io.ea-intel.build-profile=$BUILD_PROFILE
ENV PYTHONUTF8=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=source /out/srv/ ./
RUN useradd -m -u 10001 mcp
USER mcp
EXPOSE 8765
CMD ["python", "server.py", "--http", "--host", "0.0.0.0", "--port", "8765"]
