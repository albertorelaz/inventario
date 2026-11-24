#!/bin/bash
# Docker en el Debian de WSL del PC, igual que en el servidor (Debian 13 con sus paquetes docker.io y
# docker-compose), para probar el inventario en el PC antes de llevarlo al servidor. Una vez, como root:
#   wsl -d Debian -u root -- bash /mnt/c/<ruta del repositorio>/docker/local/instalar_docker.sh
# Si tiene que activar systemd, termina con el código 2: entonces se reinicia WSL (en Windows: wsl --shutdown) y se
# vuelve a lanzar.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)

echo "== 1. systemd (Docker arranca solo, como en el servidor)"
if ! grep -qs '^systemd=true' /etc/wsl.conf; then
  printf '[boot]\nsystemd=true\n' >> /etc/wsl.conf
  echo "   activado en /etc/wsl.conf: reinicia WSL (wsl --shutdown) y vuelve a lanzar este script"
  exit 2
fi
echo "   ya estaba"

echo "== 2. Debian 13 (trixie), como el servidor"
# shellcheck source=/dev/null
. /etc/os-release
if [ "$VERSION_CODENAME" != trixie ]; then
  echo "   el Debian de WSL es el $VERSION_ID ($VERSION_CODENAME): se actualiza a trixie (unos minutos)"
  sed -i "s/\b$VERSION_CODENAME\b/trixie/g" /etc/apt/sources.list /etc/apt/sources.list.d/* 2>/dev/null || true
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get -y -q -o Dpkg::Options::=--force-confold full-upgrade
else
  echo "   ya lo es"
fi

echo "== 3. Docker y Compose"
apt-get update -q
DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends \
  docker.io docker-cli docker-compose docker-buildx openssl ca-certificates
mkdir -p /etc/docker
# redes internas de Docker en 10.254.0.0/16, como en el servidor (las de serie chocan con un segmento de la red)
cp "$REPO/docker/servidor/daemon.json" /etc/docker/daemon.json
systemctl enable docker >/dev/null
systemctl restart docker
echo "   Docker $(docker version --format '{{.Server.Version}}') · Compose $(docker compose version --short)"
