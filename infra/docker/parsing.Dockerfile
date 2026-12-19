ARG PARSER_CACHE_IMAGE=python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
FROM ${PARSER_CACHE_IMAGE} AS parser-cache
USER root
RUN mkdir -p /root/.cache/uv /models
FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
COPY --from=uv /uv /usr/local/bin/uv
RUN rm /etc/apt/sources.list.d/debian.sources \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261108T000000Z bookworm main' > /etc/apt/sources.list \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20261108T000000Z bookworm-security main' >> /etc/apt/sources.list \
    && apt-get update && apt-get install -y --no-install-recommends poppler-utils libglib2.0-0 libgl1 libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY infra/parsing/pyproject.toml infra/parsing/uv.lock ./
COPY --from=parser-cache /root/.cache/uv /root/.cache/uv
RUN UV_HTTP_TIMEOUT=300 UV_CONCURRENT_DOWNLOADS=4 uv sync --locked --no-dev && rm /usr/local/bin/uv
ENV PATH="/app/.venv/bin:$PATH" HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
COPY infra/parsing/models.lock.json infra/parsing/download_models.py ./
COPY --from=parser-cache /models /models
RUN python download_models.py && chmod -R a+rX /models
COPY services/agent/src/menumotion_agent/parsing.py /app/parsing.py
COPY infra/parsing/stamp_runtime.py /app/stamp_runtime.py
RUN python /app/stamp_runtime.py
USER 10001:10001
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp OMP_NUM_THREADS=2
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "240", "python", "-I", "/app/parsing.py"]
