#!/usr/bin/env bash
# earth-agent model server: Ollama + one model, behind an HTTPS gateway that
# answers only requests carrying a secret token (ADR 0041).
#
# Run once on a fresh Ubuntu 24.04 (aarch64) Oracle Cloud "Always Free"
# Ampere A1 instance, as root:
#
#     sudo MODEL_HOST=203-0-113-7.sslip.io bash setup.sh
#
# MODEL_HOST is the public hostname Caddy gets an HTTPS certificate for.
# <your-ip-with-dashes>.sslip.io resolves to your IP with no account needed.
# Safe to re-run: it keeps an existing token and only changes what differs.
set -euo pipefail

MODEL="${MODEL:-qwen3.5:2b-q4_K_M}"
MODEL_HOST="${MODEL_HOST:?set MODEL_HOST, e.g. MODEL_HOST=203-0-113-7.sslip.io}"
STATE_DIR=/etc/earth-agent-model
TOKEN_FILE="$STATE_DIR/token"

if [[ $EUID -ne 0 ]]; then
  echo "run as root: sudo MODEL_HOST=$MODEL_HOST bash $0" >&2
  exit 1
fi

say() { printf '\n==> %s\n' "$*"; }

# --- 1. Ollama, listening on this machine only ------------------------------------
say "Installing Ollama"
if ! command -v ollama >/dev/null 2>&1; then
  curl -fsSL https://ollama.com/install.sh | sh
fi

mkdir -p /etc/systemd/system/ollama.service.d
cat > /etc/systemd/system/ollama.service.d/earth-agent.conf <<'EOF'
[Service]
# Only the gateway on this machine may reach Ollama; it has no auth of its own.
Environment="OLLAMA_HOST=127.0.0.1:11434"
# Keep the model in memory: a cold load costs seconds on every first request.
Environment="OLLAMA_KEEP_ALIVE=-1"
# Two ARM cores: one request at a time is faster than two sharing them.
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
EOF
systemctl daemon-reload
systemctl enable ollama >/dev/null
systemctl restart ollama

for _ in $(seq 1 30); do
  curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break
  sleep 1
done

say "Downloading the model ($MODEL) - a few minutes"
ollama pull "$MODEL"

# --- 2. The secret token ---------------------------------------------------------
say "Creating the access token"
install -d -m 750 -o root -g root "$STATE_DIR"
if [[ ! -s "$TOKEN_FILE" ]]; then
  openssl rand -hex 32 > "$TOKEN_FILE"
fi
chmod 600 "$TOKEN_FILE"
TOKEN="$(cat "$TOKEN_FILE")"

# --- 3. Caddy: HTTPS, the token check, and only the two endpoints the app uses ----
say "Installing the Caddy HTTPS gateway"
if ! command -v caddy >/dev/null 2>&1; then
  apt-get update -q
  apt-get install -y -q debian-keyring debian-archive-keyring apt-transport-https curl gnupg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
    | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
    > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q
  apt-get install -y -q caddy
fi

cat > /etc/caddy/Caddyfile <<EOF
# Managed by earth-agent deploy/model-server/setup.sh - re-run it to change.
$MODEL_HOST {
	# The app's two calls, and only with the token. Everything else - pulling,
	# deleting or copying models, any request without the token - gets 401.
	@allowed {
		path /api/chat /api/tags
		header Authorization "Bearer $TOKEN"
	}
	handle @allowed {
		reverse_proxy 127.0.0.1:11434
	}
	handle {
		respond "unauthorized" 401
	}
	request_body {
		max_size 64KB
	}
	log {
		output file /var/log/caddy/model-access.log
		format json
	}
}
EOF
chown root:caddy /etc/caddy/Caddyfile
chmod 640 /etc/caddy/Caddyfile
mkdir -p /var/log/caddy && chown caddy:caddy /var/log/caddy
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
systemctl enable caddy >/dev/null
systemctl restart caddy

# --- 4. The instance firewall ------------------------------------------------------
# Oracle's Ubuntu images ship iptables rules that reject everything but SSH,
# in addition to the VCN security list (open 80 and 443 there too; see README).
say "Opening ports 80 and 443 in the instance firewall"
for port in 80 443; do
  if ! iptables -C INPUT -p tcp --dport "$port" -m state --state NEW -j ACCEPT 2>/dev/null; then
    iptables -I INPUT 5 -p tcp --dport "$port" -m state --state NEW -j ACCEPT
  fi
done
if command -v netfilter-persistent >/dev/null 2>&1; then
  netfilter-persistent save >/dev/null
fi

# --- 5. Warm the model so the first real question is not the slow one --------------
say "Loading the model into memory"
curl -fsS http://127.0.0.1:11434/api/chat -d "{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"ok\"}],\"stream\":false,\"think\":false,\"keep_alive\":-1,\"options\":{\"num_predict\":1}}" >/dev/null

say "Done"
cat <<EOF

  Model server:  https://$MODEL_HOST
  Model:         $MODEL
  Token:         stored in $TOKEN_FILE  (show it with: sudo cat $TOKEN_FILE)

  Set these in the app (Vercel project settings -> Environment Variables,
  and in your local .env to use it from your laptop):

    EARTH_AGENT_OLLAMA_BASE_URL=https://$MODEL_HOST
    EARTH_AGENT_OLLAMA_API_KEY=<the token>
    EARTH_AGENT_REWRITE_MODEL=$MODEL
    EARTH_AGENT_REPORT_MODEL=$MODEL

  Then check it from your own machine:
    MODEL_HOST=$MODEL_HOST MODEL_TOKEN=<the token> bash check.sh

EOF
