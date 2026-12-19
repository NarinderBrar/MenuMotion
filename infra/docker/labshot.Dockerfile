# Task 4.7.8 lab thumbnails. Rebuild menumotion-services:local first: it carries the built
# lab bundle (apps/studio/dist/lab), whose digest must equal the API's.
FROM menumotion-services:local
USER root
# Snapshot fixes OS package versions (same snapshot as the cpu target).
RUN rm /etc/apt/sources.list.d/debian.sources \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261108T000000Z bookworm main' > /etc/apt/sources.list \
    && echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20261108T000000Z bookworm-security main' >> /etc/apt/sources.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends chromium fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
RUN /app/.venv/bin/python -m ensurepip \
    && /app/.venv/bin/python -m pip install --no-cache-dir \
       playwright==1.56.0 greenlet==3.5.6 pyee==13.0.1 typing-extensions==4.16.0
ENV HOME=/tmp XDG_CACHE_HOME=/tmp/cache
USER studio
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "50", "python", "-I", "-m", "menumotion_agent.lab_thumbnail"]
