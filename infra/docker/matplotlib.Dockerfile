# Rebuild menumotion-services:local first to synchronize exact source versions.
FROM menumotion-services:local
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
RUN /app/.venv/bin/python -m ensurepip \
    && /app/.venv/bin/python -m pip install --no-cache-dir \
       numpy==2.5.4 matplotlib==3.11.2 contourpy==1.3.3 cycler==0.12.1 \
       fonttools==4.60.1 kiwisolver==1.4.9 packaging==25.0 pillow==12.0.0 \
       pyparsing==3.2.5 python-dateutil==2.9.0.post0 six==1.17.0
ENV HOME=/tmp XDG_CACHE_HOME=/tmp/cache MPLCONFIGDIR=/tmp/matplotlib
USER studio
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "40", "python", "-I", "-m", "menumotion_agent.adapters.sandbox"]
