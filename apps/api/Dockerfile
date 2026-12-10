FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TESTDATA_ROOT=/data/testdata \
    UPLOAD_ROOT=/data/uploads

WORKDIR /app

COPY apps/api/requirements.txt /app/requirements.txt
RUN if python -c "import socket; s=socket.create_connection(('mirrors.cloud.aliyuncs.com', 80), 2); s.close()" 2>/dev/null; then \
        pip install --no-cache-dir --prefer-binary -i http://mirrors.cloud.aliyuncs.com/pypi/simple --trusted-host mirrors.cloud.aliyuncs.com -r /app/requirements.txt; \
    else \
        pip install --no-cache-dir --prefer-binary -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn -r /app/requirements.txt \
        || pip install --no-cache-dir --prefer-binary -r /app/requirements.txt; \
    fi

COPY apps/api /app
COPY packages/shared-specs /packages/shared-specs

RUN mkdir -p /data/testdata /data/uploads

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"

CMD ["sh", "-c", "alembic upgrade head && python -m app.seed && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${UVICORN_WORKERS:-1} --http httptools --loop uvloop"]
