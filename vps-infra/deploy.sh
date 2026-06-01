#!/usr/bin/env bash
#
# deploy.sh — Déploiement / mise à jour de Chess Agent sur le VPS.
#
# Workflow RÉCURRENT : à relancer à chaque mise à jour du code.
#   git pull → rebuild → up (overlay prod) → attente du backend → état.
#
# Prérequis (one-time, voir vps-infra/README.md) :
#   - .env de prod rempli (clés OpenAI/YouTube, JWT_SECRET, ENVIRONMENT=production)
#   - collection Milvus déjà peuplée via ./vps-infra/seed-milvus.sh
#   - sous-domaine chess-agent.duckdns.org + bloc Caddyfile global en place
#
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.prod.yml"

if [ ! -f .env ]; then
  echo "ERREUR : .env absent dans $APP_DIR. Copie .env.example et remplis-le (voir vps-infra/README.md)." >&2
  exit 1
fi

echo "==> git pull (fast-forward only)"
git pull --ff-only

echo "==> build + démarrage (overlay prod, sans ports exposés)"
$COMPOSE up -d --build

echo "==> Attente du backend (Milvus recharge la collection ~90-120s à froid)…"
ok=0
for i in $(seq 1 30); do  # 30 × 10s = 5 min max
  if $COMPOSE exec -T backend python -c \
     "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/api/v1/healthcheck').getcode()==200 else 1)" \
     2>/dev/null; then
    echo "    backend OK (healthcheck 200)."
    ok=1
    break
  fi
  echo "    …pas encore prêt ($i/30)"
  sleep 10
done

echo "==> État des services :"
$COMPOSE ps

if [ "$ok" -ne 1 ]; then
  echo ""
  echo "ATTENTION : le backend n'a pas répondu 200 dans le délai. Inspecte les logs :" >&2
  echo "  $COMPOSE logs --tail 50 backend" >&2
  echo "(Cause fréquente au 1er lancement : collection Milvus absente → lance d'abord ./vps-infra/seed-milvus.sh)" >&2
  exit 1
fi

echo ""
echo "==> Déploiement terminé. Vérifie : curl https://chess-agent.duckdns.org/api/v1/healthcheck"
