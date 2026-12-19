FROM ubuntu:24.04@sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates xz-utils python3 \
        libx11-6 libxi6 libxxf86vm1 libxrender1 libxfixes3 libxkbcommon0 \
        libsm6 libice6 libgl1 libegl1 libopengl0 libxext6 libgomp1 libdbus-1-3 \
        libxrandr2 libxcursor1 libxinerama1 libwayland-client0 libwayland-cursor0 \
        libwayland-egl1 libvulkan1 libgl1-mesa-dri \
    && mkdir -p /opt/nvidia \
    && dpkg-query -W > /opt/package-versions.txt \
    && rm -rf /var/lib/apt/lists/*
COPY blender-4.5.15-linux-x64.tar.xz /tmp/blender.tar.xz
RUN echo '0d2b8bb2efe97e6c8eb57de6b7322f8800e1984e3125b60decca5f6771e4773e  /tmp/blender.tar.xz' | sha256sum -c - \
    && tar -xJf /tmp/blender.tar.xz -C /opt \
    && mv /opt/blender-4.5.15-linux-x64 /opt/blender \
    && rm /tmp/blender.tar.xz
ENV PATH="/opt/blender:$PATH" HOME=/tmp \
    LD_LIBRARY_PATH=/opt/nvidia \
    __EGL_VENDOR_LIBRARY_FILENAMES=/opt/nvidia/10_nvidia.json
WORKDIR /tmp
USER 10001:10001
ENTRYPOINT ["blender"]
