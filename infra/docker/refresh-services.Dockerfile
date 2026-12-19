# Source-only development refresh; preserve the installed, locked dependencies.
FROM menumotion-services:local
USER root
COPY uv.lock pyproject.toml /tmp/menumotion-refresh/
COPY services/api/pyproject.toml /tmp/menumotion-refresh/api.toml
COPY services/agent/pyproject.toml /tmp/menumotion-refresh/agent.toml
COPY services/pipeline/pyproject.toml /tmp/menumotion-refresh/pipeline.toml
COPY packages/spec-types/pyproject.toml /tmp/menumotion-refresh/spec-types.toml
RUN python -I -c "from pathlib import Path; pairs={'uv.lock':'uv.lock','pyproject.toml':'pyproject.toml','services/api/pyproject.toml':'api.toml','services/agent/pyproject.toml':'agent.toml','services/pipeline/pyproject.toml':'pipeline.toml','packages/spec-types/pyproject.toml':'spec-types.toml'}; assert all((Path('/app')/old).read_bytes()==(Path('/tmp/menumotion-refresh')/new).read_bytes() for old,new in pairs.items()), 'Dependencies changed; use make stack-up'" \
    && rm -rf /tmp/menumotion-refresh
COPY services /app/services
COPY apps/studio/public /app/apps/studio/public
COPY apps/studio/dist/app /app/apps/studio/dist/app
COPY apps/studio/dist/lab /app/apps/studio/dist/lab
COPY packages/spec-types/python /app/packages/spec-types/python
COPY infra/migrations /app/infra/migrations
COPY infra/parsing/runtime.json /app/infra/parsing/runtime.json
USER studio
