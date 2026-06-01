#!/usr/bin/env bash
#
# seed-milvus.sh — Ingestion ONE-TIME du corpus Wikichess dans Milvus.
#
# À lancer UNE SEULE FOIS, au tout premier déploiement (ou après un
# `down -v` qui a effacé le volume milvus_data). La collection persiste
# ensuite dans le volume Docker `milvus_data`.
#
# Pourquoi un script dédié et pas un simple `docker compose exec` ?
#   1. Le backend refuse de démarrer tant que la collection Milvus est absente
#      (app/main.py lève RuntimeError) → il crash-loop → `exec` impossible.
#      On passe donc par `run --rm` (conteneur éphémère qui override la commande
#      uvicorn : pas de lifespan, donc pas de crash).
#   2. Les données Wikichess sont gitignorées → absentes après `git clone`.
#      On les régénère : fetch (Wikipedia) → chunk → ingest (OpenAI + Milvus).
#   3. /app/data n'est pas un volume monté → les 3 étapes DOIVENT tourner dans
#      le MÊME conteneur, sinon les fichiers intermédiaires sont perdus.
#   4. ingest_chunks.py lit MILVUS_HOST_OVERRIDE (défaut "localhost"). Dans le
#      conteneur, localhost ≠ Milvus → on force MILVUS_HOST_OVERRIDE=milvus
#      le temps de l'ingestion uniquement (jamais dans le .env persistant).
#
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.prod.yml"

echo "==> Démarrage des dépendances data (etcd + minio + milvus)…"
$COMPOSE up -d etcd minio milvus

echo "==> Attente que Milvus soit healthy (~90s à froid)…"
for i in $(seq 1 36); do  # 36 × 5s = 3 min max
  status="$(docker inspect --format '{{.State.Health.Status}}' chess_agent_milvus 2>/dev/null || echo 'starting')"
  if [ "$status" = "healthy" ]; then
    echo "    Milvus healthy."
    break
  fi
  if [ "$i" -eq 36 ]; then
    echo "ERREUR : Milvus n'est pas devenu healthy en 3 min. Vérifie : $COMPOSE logs milvus" >&2
    exit 1
  fi
  echo "    …milvus = $status ($i/36)"
  sleep 5
done

echo "==> Ingestion Wikichess (fetch → chunk → ingest) dans UN conteneur éphémère…"
# --build : reconstruit l'image backend pour embarquer scripts/ (sinon /app/scripts absent).
$COMPOSE run --rm --build -e MILVUS_HOST_OVERRIDE=milvus backend bash -lc \
  "python scripts/fetch_wikichess.py && python scripts/chunk_wikichess.py && python scripts/ingest_chunks.py"

echo "==> OK — collection 'wikichess_chunks' peuplée. Tu peux lancer ./vps-infra/deploy.sh"
