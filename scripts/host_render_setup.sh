#!/usr/bin/env bash
# Tools for the local host render mode (token plan Step 6; owner request 2026-11-21).
# Installs Manim into the project environment and the pinned Blender under .cache/,
# and checks the system packages. It never runs sudo: missing system packages are
# printed as one apt command for the owner to run.
set -euo pipefail
cd "$(dirname "$0")/.."

MANIM_VERSION="0.22.1"   # same as infra/docker/manim.Dockerfile
BLENDER_VERSION="4.5.16" # same as blender_adapter.BLENDER_VERSION
BLENDER_SHA256="23432b064977908beb1ab4b7f32f024e7331105c875c187dce002aff84b10c11"
BLENDER_URL="https://download.blender.org/release/Blender4.5/blender-${BLENDER_VERSION}-linux-x64.tar.xz"
CACHE=".cache/blender"

missing=()
for tool in ffmpeg latex dvisvgm pkg-config; do
  command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
fc-list 2>/dev/null | grep -qi "DejaVu Sans" || missing+=("fonts-dejavu-core")
if ((${#missing[@]})); then
  echo "Missing system tools: ${missing[*]}"
  echo "Run once:"
  echo "  sudo apt-get install -y ffmpeg texlive-latex-base texlive-latex-recommended \\"
  echo "    texlive-fonts-recommended texlive-latex-extra dvisvgm fonts-dejavu-core \\"
  echo "    build-essential pkg-config libcairo2-dev libpango1.0-dev"
fi

echo "Installing manim==${MANIM_VERSION} into the project environment"
env -u PYTHONPATH uv pip install "manim==${MANIM_VERSION}"

mkdir -p "$CACHE"
archive="$CACHE/blender-${BLENDER_VERSION}-linux-x64.tar.xz"
target="$CACHE/blender-${BLENDER_VERSION}-linux-x64"
if [[ ! -x "$target/blender" ]]; then
  if [[ ! -f "$archive" ]]; then
    echo "Downloading Blender ${BLENDER_VERSION}"
    curl -fL --retry 3 -o "$archive.part" "$BLENDER_URL"
    mv "$archive.part" "$archive"
  fi
  echo "${BLENDER_SHA256}  ${archive}" | sha256sum --check --status \
    || { echo "Blender checksum differs; delete $archive and retry"; exit 1; }
  tar -xJf "$archive" -C "$CACHE"
fi
"$target/blender" --version | head -1

echo
echo "Host render tools are ready. Start workers with:"
echo "  MENUMOTION_RENDER_MODE=host make workers"
echo "and run the dispatcher with MENUMOTION_RENDER_MODE=host for generated previews."
((${#missing[@]})) && echo "(Install the missing system tools above first.)"
exit 0
