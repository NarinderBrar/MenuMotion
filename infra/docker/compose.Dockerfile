# Rebuild menumotion-services:local first so the reviewed Python sources are current.
FROM menumotion-services:local
USER root
# Same immutable Debian snapshot as the menumotion-cpu target.
RUN rm /etc/apt/sources.list.d/debian.sources \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261108T000000Z bookworm main' > /etc/apt/sources.list \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20261108T000000Z bookworm-security main' >> /etc/apt/sources.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
ENV HOME=/tmp
USER studio
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "1650", "python", "-I", "-m", "menumotion_agent.compose_sandbox"]
