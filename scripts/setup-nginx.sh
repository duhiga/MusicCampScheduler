#!/usr/bin/env bash
# Installs nginx + certbot on Ubuntu/Debian, reverse-proxies your domain to the
# app listening on 127.0.0.1:<port>, and obtains a Let's Encrypt certificate
# with automatic HTTP->HTTPS redirect and auto-renewal.
#
# Usage: sudo ./setup-nginx.sh <domain> <email> [upstream_port]
# Example: sudo ./setup-nginx.sh example.com me@example.com 8080
#
# Before running: the domain's DNS A/AAAA record must point at this server,
# and ports 80 and 443 must be reachable from the internet.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Please run as root: sudo $0 <domain> <email> [upstream_port]" >&2
  exit 1
fi

DOMAIN="${1:-}"
EMAIL="${2:-}"
PORT="${3:-8080}"

if [[ -z "$DOMAIN" || -z "$EMAIL" ]]; then
  echo "Usage: sudo $0 <domain> <email> [upstream_port]" >&2
  exit 1
fi
if ! [[ "$DOMAIN" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]]; then
  echo "'$DOMAIN' doesn't look like a valid domain name." >&2
  exit 1
fi
if ! [[ "$PORT" =~ ^[0-9]+$ ]]; then
  echo "Upstream port must be a number." >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive

echo "==> Installing nginx and certbot"
apt-get update
apt-get install -y nginx certbot python3-certbot-nginx

echo "==> Writing nginx site config for $DOMAIN -> 127.0.0.1:$PORT"
CONF="/etc/nginx/sites-available/${DOMAIN}"
cat > "$CONF" <<'EOF'
server {
    listen 80;
    listen [::]:80;
    server_name __DOMAIN__;

    client_max_body_size 10m;

    location / {
        proxy_pass http://127.0.0.1:__PORT__;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }
}
EOF
sed -i "s/__DOMAIN__/${DOMAIN}/g; s/__PORT__/${PORT}/g" "$CONF"

ln -sf "$CONF" "/etc/nginx/sites-enabled/${DOMAIN}"
rm -f /etc/nginx/sites-enabled/default

nginx -t
systemctl enable --now nginx
systemctl reload nginx

# Open the firewall if ufw is active
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  echo "==> Opening ports 80/443 in ufw"
  ufw allow 'Nginx Full'
fi

echo "==> Requesting Let's Encrypt certificate"
certbot --nginx \
  -d "$DOMAIN" \
  -m "$EMAIL" \
  --agree-tos --no-eff-email \
  --non-interactive \
  --redirect

echo "==> Testing automatic renewal"
certbot renew --dry-run

echo
echo "==> Done. Visit https://${DOMAIN}"
echo "    Renewal runs automatically via the certbot systemd timer:"
systemctl list-timers 'certbot*' --no-pager || true