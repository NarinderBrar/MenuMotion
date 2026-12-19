FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
RUN rm /etc/apt/sources.list.d/debian.sources \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261108T000000Z bookworm main' > /etc/apt/sources.list \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20261108T000000Z bookworm-security main' >> /etc/apt/sources.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends clamav clamav-freshclam file poppler-utils ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /opt/clamdb \
    && printf 'DatabaseDirectory /opt/clamdb\nDatabaseOwner root\nDatabaseMirror database.clamav.net\nForeground true\nMaxAttempts 2\nConnectTimeout 10\nReceiveTimeout 30\n' > /tmp/freshclam.conf
# Signature downloads happen during an explicit local build, never during ingest.
ARG SIGNATURE_REFRESH
RUN test -n "$SIGNATURE_REFRESH" && freshclam --config-file=/tmp/freshclam.conf --stdout && chmod -R a+rX /opt/clamdb
COPY services/agent/src/menumotion_agent/ingest.py /app/ingest.py
USER 10001:10001
ENV PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "180", "python", "-I", "/app/ingest.py"]
