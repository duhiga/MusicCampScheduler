#!/usr/bin/env bash
# Installs git, Docker Engine and the Docker Compose plugin on Debian/Ubuntu.
# Usage: sudo ./install-deps.sh
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Please run as root: sudo $0" >&2
  exit 1
fi

. /etc/os-release
case "$ID" in
  ubuntu|debian) ;;
  *)
    echo "Unsupported OS '$ID'. This script supports Debian and Ubuntu." >&2
    exit 1
    ;;
esac
CODENAME="${UBUNTU_CODENAME:-$VERSION_CODENAME}"

export DEBIAN_FRONTEND=noninteractive

echo "==> Removing conflicting distro packages (if any)"
apt-get remove -y docker.io docker-compose docker-doc podman-docker containerd runc 2>/dev/null || true

echo "==> Installing prerequisites and git"
apt-get update
apt-get upgrade -y
apt-get install -y ca-certificates curl git

echo "==> Adding Docker's official apt repository"
install -m 0755 -d /etc/apt/keyrings
curl -fsSL "https://download.docker.com/linux/${ID}/gpg" -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/${ID} ${CODENAME} stable" \
  > /etc/apt/sources.list.d/docker.list

echo "==> Installing Docker Engine and Compose plugin"
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

systemctl enable --now docker

# Let the invoking user run docker without sudo (takes effect after re-login).
# Note: membership of the docker group is effectively root-equivalent.
if [[ -n "${SUDO_USER:-}" && "$SUDO_USER" != "root" ]]; then
  usermod -aG docker "$SUDO_USER"
  echo "==> Added $SUDO_USER to the docker group (log out and back in to apply)"
fi

echo
echo "==> Done"
git --version
docker --version
docker compose version