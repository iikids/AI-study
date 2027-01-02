FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TESTDATA_ROOT=/data/testdata \
    UPLOAD_ROOT=/data/uploads

WORKDIR /app

# Lightweight media toolchain for 1080p Vibe MP4 export (ffmpeg + Noto CJK + DejaVu Mono; no Chromium)
RUN if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
        if python -c "import socket; s=socket.create_connection(('mirrors.cloud.aliyuncs.com', 80), 2); s.close()" 2>/dev/null; then \
            sed -i 's|http://deb.debian.org|http://mirrors.cloud.aliyuncs.com|g' /etc/apt/sources.list.d/debian.sources; \
        elif python -c "import socket; s=socket.create_connection(('mirrors.aliyun.com', 80), 2); s.close()" 2>/dev/null; then \
            sed -i 's|http://deb.debian.org|http://mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources; \
        fi; \
    fi && \
    apt-get update && \
    apt-get install -y --no-install-recommends \
        ffmpeg \
        fonts-noto-cjk \
        fonts-dejavu-core && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

COPY apps/api/requirements.txt /app/requirements.txt
RUN if python -c "import socket; s=socket.create_connection(('mirrors.cloud.aliyuncs.com', 80), 2); s.close()" 2>/dev/null; then \
        pip install --no-cache-dir --prefer-binary -i http://mirrors.cloud.aliyuncs.com/pypi/simple --trusted-host mirrors.cloud.aliyuncs.com -r /app/requirements.txt && \
        python -c "import PIL" 2>/dev/null || pip install --no-cache-dir --prefer-binary -i http://mirrors.cloud.aliyuncs.com/pypi/simple --trusted-host mirrors.cloud.aliyuncs.com "Pillow>=10.0.0"; \
    else \
        (pip install --no-cache-dir --prefer-binary -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn -r /app/requirements.txt \
        || pip install --no-cache-dir --prefer-binary -r /app/requirements.txt) && \
        python -c "import PIL" 2>/dev/null || pip install --no-cache-dir --prefer-binary "Pillow>=10.0.0"; \
    fi

# V7 Stage 2/3 real-machine C++17 verification toolchain (g++ + ASan/UBSan) for batch auditor/importer
RUN apt-get update && \
    apt-get install -y --no-install-recommends g++ && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

COPY apps/api /app
COPY scripts/audit_prerequisite_alignment.py /app/scripts/audit_prerequisite_alignment.py
COPY scripts/clean_v6_problems_db.py /app/scripts/clean_v6_problems_db.py
COPY scripts/v7_fix_phase1_monsters.py /app/scripts/v7_fix_phase1_monsters.py
COPY packages/shared-specs /packages/shared-specs

RUN mkdir -p /data/testdata /data/uploads /data/uploads/audio/vibe /data/uploads/videos/vibe /data/uploads/pptx /data/uploads/images /data/uploads/images/handouts

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"

# The demo seeder edits users, teaching materials and on-disk test cases.
# Run it explicitly in an isolated demo only. Existing schools use scripts.oi_release.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${UVICORN_WORKERS:-1} --http httptools --loop uvloop"]
