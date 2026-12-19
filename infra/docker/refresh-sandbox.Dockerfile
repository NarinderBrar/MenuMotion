# Reuse a previously built native runtime only for Python source changes.
# Runtime/Dockerfile changes require the ordinary full build.
ARG SANDBOX_IMAGE
FROM ${SANDBOX_IMAGE}
USER root
COPY --from=menumotion-services:local /app/uv.lock /tmp/menumotion-current-uv.lock
RUN cmp /app/uv.lock /tmp/menumotion-current-uv.lock && rm /tmp/menumotion-current-uv.lock
COPY --from=menumotion-services:local /app/services /app/services
COPY --from=menumotion-services:local /app/packages/spec-types/python /app/packages/spec-types/python
USER studio
