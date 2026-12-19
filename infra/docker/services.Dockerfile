FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS services
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY services ./services
COPY apps/studio/public ./apps/studio/public
COPY apps/studio/dist/app ./apps/studio/dist/app
COPY apps/studio/dist/lab ./apps/studio/dist/lab
COPY packages/spec-types/pyproject.toml ./packages/spec-types/pyproject.toml
COPY packages/spec-types/python ./packages/spec-types/python
COPY infra/migrations ./infra/migrations
COPY infra/parsing/runtime.json ./infra/parsing/runtime.json
RUN uv sync --locked --all-packages --no-dev && useradd --uid 10001 --create-home studio && rm /usr/local/bin/uv
USER studio
CMD ["uvicorn", "menumotion_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]

FROM services AS cpu
USER root
COPY --from=uv /uv /usr/local/bin/uv
# Snapshot fixes OS package versions, including ffmpeg and Chromium.
RUN rm /etc/apt/sources.list.d/debian.sources \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261108T000000Z bookworm main' > /etc/apt/sources.list \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20261108T000000Z bookworm-security main' >> /etc/apt/sources.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg chromium libcairo2-dev libpango1.0-dev pkg-config gcc g++ \
    && rm -rf /var/lib/apt/lists/*
RUN uv sync --locked --all-packages --no-dev --group render && rm /usr/local/bin/uv
ENV MPLCONFIGDIR=/tmp/matplotlib HOME=/tmp
USER studio
CMD ["python", "/app/infra/docker/cpu_smoke.py"]
COPY infra/docker/cpu_smoke.py /app/infra/docker/cpu_smoke.py
