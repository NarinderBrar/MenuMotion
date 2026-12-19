# Lead: docker build -f infra/docker/manim.Dockerfile -t menumotion-manim:local .
# Rebuild menumotion-services:local first so host and sandbox source hashes match.
FROM menumotion-services:local
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       build-essential pkg-config libcairo2-dev libpango1.0-dev ffmpeg \
       texlive-latex-base texlive-latex-recommended texlive-fonts-recommended \
       texlive-latex-extra dvisvgm fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
# The services venv has no pip; bootstrap it explicitly without changing lockfiles.
RUN /app/.venv/bin/python -m ensurepip \
    && /app/.venv/bin/python -m pip install --no-cache-dir manim==0.22.1
ENV HOME=/tmp XDG_CACHE_HOME=/tmp/cache TEXMFVAR=/tmp/texmf-var TEXMFCONFIG=/tmp/texmf-config
USER studio
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "175", "python", "-I", "-m", "menumotion_agent.adapters.sandbox"]
