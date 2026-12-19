FROM scratch AS blender_distribution
ADD --checksum=sha256:23432b064977908beb1ab4b7f32f024e7331105c875c187dce002aff84b10c11 https://download.blender.org/release/Blender4.5/blender-4.5.16-linux-x64.tar.xz /blender.tar.xz

FROM menumotion-services:local
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends xz-utils libx11-6 libxi6 libxxf86vm1 \
       libxfixes3 libxrender1 libgl1 libegl1 libsm6 libice6 libxkbcommon0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=blender_distribution /blender.tar.xz /tmp/blender.tar.xz
RUN mkdir /opt/blender && tar -xJf /tmp/blender.tar.xz --strip-components=1 -C /opt/blender \
    && rm /tmp/blender.tar.xz
ENV PATH="/opt/blender:$PATH"
ENV HOME=/tmp XDG_CACHE_HOME=/tmp/cache
USER studio
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "175", "python", "-I", "-m", "menumotion_agent.adapters.sandbox"]
