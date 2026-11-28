# 배포 환경 E2E 실행기 이미지 (DEC-43). Container Apps Job으로 환경 안에서 RFC 챗봇 역할을 대신한다
FROM python:3.12-slim AS source
ARG BUILD_PROFILE=dev
COPY azure_e2e.py /src/e2e/
COPY --from=tools strip_comments.py /tools/strip_comments.py
RUN if [ "$BUILD_PROFILE" = "prod" ]; then python /tools/strip_comments.py /src/e2e /out/e2e; \
    else mkdir -p /out && cp -r /src/e2e /out/e2e; fi

FROM python:3.12-slim
ARG BUILD_PROFILE=dev
ARG GIT_COMMIT=unknown
LABEL org.opencontainers.image.revision=$GIT_COMMIT io.ea-intel.build-profile=$BUILD_PROFILE
ENV PYTHONUTF8=1 PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir "httpx>=0.27,<1" && useradd -m -u 10001 e2e
COPY --from=source /out/e2e/azure_e2e.py /e2e/azure_e2e.py
USER e2e
CMD ["python", "/e2e/azure_e2e.py"]
