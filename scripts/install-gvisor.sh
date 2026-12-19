#!/usr/bin/env bash
# Host administration only; never called by setup or stack-up.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then
  echo 'Run: sudo bash scripts/install-gvisor.sh' >&2
  exit 1
fi
command -v docker >/dev/null
apt-get update
apt-get install -y ca-certificates curl gnupg
curl -fsSL https://gvisor.dev/archive.key | gpg --dearmor --yes -o /usr/share/keyrings/menumotion-gvisor.gpg
architecture=$(dpkg --print-architecture)
case "$architecture" in amd64|arm64) ;; *) echo 'Unsupported architecture' >&2; exit 1 ;; esac
printf 'deb [arch=%s signed-by=/usr/share/keyrings/menumotion-gvisor.gpg] https://storage.googleapis.com/gvisor/releases release main\n' "$architecture" > /etc/apt/sources.list.d/menumotion-gvisor.list
apt-get update
apt-get install -y runsc
# Merge the runtime into Docker's existing configuration; preserve other runtimes.
runsc install
# Reload picks up the runtime without restarting unrelated containers.
systemctl reload docker
runsc --version
docker info --format '{{json .Runtimes}}'
docker run --rm --runtime=runsc --network none hello-world
