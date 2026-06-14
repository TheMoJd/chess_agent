#!/usr/bin/env bash
#
# backup-mongo.sh — Dump quotidien de la base `chess_agent` avec rotation.
#
# Pourquoi : un wipe (incident sécurité, fausse manip, `down -v`) ne doit plus
# jamais coûter toutes les données. On garde 7 jours de dumps glissants.
#
# Le dump tourne DANS le conteneur Mongo (mongodump --archive --gzip vers stdout)
# et l'archive est écrite sur l'hôte. Les identifiants root sont lus depuis les
# variables d'env du conteneur (MONGO_INITDB_ROOT_*) → jamais en clair dans la
# ligne de commande ni dans l'historique shell.
#
# Installation cron (sur le VPS, en tant que `<ssh-user>`) :
#   crontab -e
#   # Dump tous les jours à 3h du matin :
#   0 3 * * * /home/<ssh-user>/apps/chess-agent/vps-infra/backup-mongo.sh >> /home/<ssh-user>/backups/chess-agent/backup.log 2>&1
#
# Restauration d'un dump :
#   docker exec -i chess_agent_mongo sh -c \
#     'mongorestore --username "$MONGO_INITDB_ROOT_USERNAME" \
#       --password "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin \
#       --archive --gzip --drop' < /home/<ssh-user>/backups/chess-agent/chess_agent-AAAAMMJJ-HHMMSS.gz
#
set -euo pipefail

CONTAINER="chess_agent_mongo"
DB="chess_agent"
BACKUP_DIR="$HOME/backups/chess-agent"
RETENTION_DAYS=7

mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d-%H%M%S)"
ARCHIVE="$BACKUP_DIR/${DB}-${STAMP}.gz"

echo "==> [$(date -Is)] Dump de '$DB' depuis le conteneur '$CONTAINER'…"
docker exec "$CONTAINER" sh -c \
  "mongodump --username \"\$MONGO_INITDB_ROOT_USERNAME\" \
     --password \"\$MONGO_INITDB_ROOT_PASSWORD\" \
     --authenticationDatabase admin \
     --db \"$DB\" --archive --gzip" \
  > "$ARCHIVE"

echo "    OK : $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"

echo "==> Rotation : suppression des dumps de plus de $RETENTION_DAYS jours…"
find "$BACKUP_DIR" -name "${DB}-*.gz" -mtime +"$RETENTION_DAYS" -delete
echo "    OK. Dumps restants : $(find "$BACKUP_DIR" -name "${DB}-*.gz" | wc -l)"
