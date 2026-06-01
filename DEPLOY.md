# Déploiement Chess Agent sur VPS Hetzner

Ce guide concerne le **déploiement en production** sur le VPS Hetzner (CX22, Ubuntu 24.04, <vps-ip>) avec Caddy global comme reverse-proxy.

Pour le développement local, voir [README.md](README.md).

> **Runbook scripté (recommandé)** : le déploiement est outillé dans
> [`vps-infra/`](vps-infra/README.md) — `seed-milvus.sh` (ingestion one-time),
> `deploy.sh` (mise à jour), `caddy-snippet.Caddyfile` (route Caddy). Ce
> `DEPLOY.md` documente le détail manuel ; en pratique, lance les scripts.

---

## Architecture

```
                Internet
                   │
                   ▼
           chess-agent.duckdns.org (HTTPS)
                   │
                   ▼
            ┌──────────────┐
            │ Caddy global │  ← terminaison HTTPS (Let's Encrypt auto)
            └──────┬───────┘
                   │ réseau Docker "web"
        ┌──────────┴──────────┐
        ▼                     ▼
  /api/*, /docs               /
        │                     │
        ▼                     ▼
   ┌─────────┐          ┌──────────┐
   │ backend │          │ frontend │
   │ FastAPI │          │  nginx   │
   └────┬────┘          └──────────┘
        │
        │ réseau Docker "chess_net"
        ├──────────┬─────────┐
        ▼          ▼         ▼
     Milvus     MongoDB    etcd/minio
```

Le **frontend** sert uniquement les statics Angular (pas de proxy /api dedans). Caddy fait la séparation `/api/*` → backend, reste → frontend.

---

## Setup one-time

### 1. DNS DuckDNS

Sur https://www.duckdns.org :
- Domaine : `chess` (donne `chess-agent.duckdns.org`)
- IP : `<vps-ip>`
- Sauver

Vérifier la propagation (~1-2 min) :
```bash
nslookup chess-agent.duckdns.org
```

### 2. Cloner le repo sur le VPS

```bash
ssh <ssh-user>@<vps-ip>
mkdir -p ~/apps
cd ~/apps
git clone <url-du-repo>.git chess-agent
cd chess-agent
```

### 3. Configurer `.env` de prod

```bash
cp .env.example .env
nano .env
```

Remplir au minimum :
- `OPENAI_API_KEY` — ta clé OpenAI
- `YOUTUBE_API_KEY` — ta clé YouTube Data API v3
- `MONGO_HOST=mongo` (default, ne pas changer en prod)
- `MILVUS_HOST=milvus` (default, ne pas changer en prod)

⚠ **Ne PAS** mettre `MONGO_HOST_OVERRIDE` ou `MILVUS_HOST_OVERRIDE` en prod — ces variables servent uniquement au dev local hors Docker.

### 4. Vérifier le réseau Docker partagé

```bash
docker network ls | grep web
```

Si absent (peu probable, Redline AI doit déjà l'avoir créé) :
```bash
docker network create web
```

### 5. Ajouter le bloc dans le Caddyfile global

Éditer `~/apps/infra/caddy/Caddyfile` (ou chemin équivalent selon ton infra) — ajouter en fin de fichier :

```caddy
# ═══════════════════════════════════════════════════
# Chess Agent FFE
# ═══════════════════════════════════════════════════
# Tuteur IA d'ouvertures aux échecs.
# Frontend Angular + Backend FastAPI/LangGraph + Milvus + MongoDB.

chess-agent.duckdns.org {
    encode gzip zstd

    # Limite l'upload (pas attendu mais défense en profondeur)
    request_body {
        max_size 10MB
    }

    # API backend + Swagger UI
    @api path /api/* /docs* /openapi.json
    handle @api {
        reverse_proxy chess_agent_backend:8000
        # Le LLM peut être long, on bump le timeout
    }

    # Tout le reste = frontend Angular (SPA)
    handle {
        reverse_proxy chess_agent_frontend:80
    }
}
```

Reload Caddy sans downtime :
```bash
cd ~/apps/infra/caddy
docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile
```

---

## Premier déploiement

⚠️ **Ordre important** : le backend refuse de démarrer tant que la collection
Milvus est absente (`app/main.py` lève `RuntimeError` → crash-loop). Il faut donc
**ingérer d'abord**, démarrer la stack ensuite.

### 1. Ingérer les chunks Wikichess (UNE FOIS)

```bash
cd ~/apps/chess-agent
bash vps-infra/seed-milvus.sh
```

Ce script démarre Milvus, attend qu'il soit `healthy` (~90s), puis régénère et
ingère ~83 chunks dans **un seul conteneur éphémère**. Détails sous le capot :

```bash
# Équivalent manuel (ce que fait seed-milvus.sh) :
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d etcd minio milvus
# … attendre que chess_agent_milvus soit healthy …
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm \
  -e MILVUS_HOST_OVERRIDE=milvus backend \
  bash -lc "python scripts/fetch_wikichess.py && python scripts/chunk_wikichess.py && python scripts/ingest_chunks.py"
```

Pourquoi pas `docker compose exec backend python …` ? Parce que (1) le backend
crash-loop tant que la collection n'existe pas → `exec` impossible, et (2)
`ingest_chunks.py` lit `MILVUS_HOST_OVERRIDE` (défaut `localhost`) — sans
`-e MILVUS_HOST_OVERRIDE=milvus`, il ne joint pas le conteneur Milvus. De plus,
les 3 étapes doivent tourner dans **le même** conteneur (`/app/data` n'est pas un
volume monté, donc les fichiers intermédiaires seraient perdus entre deux `run`).

### 2. Démarrer la stack complète

```bash
bash vps-infra/deploy.sh
```

Ou, manuellement :

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps    # tous UP, milvus "healthy"
docker compose -f docker-compose.yml -f docker-compose.prod.yml logs -f backend
```

Au démarrage, Milvus recharge la collection en mémoire (~90-120s à froid) avant
que le backend réponde — c'est normal.

### Vérifier

Ouvre `https://chess-agent.duckdns.org` dans un navigateur :
- Premier accès : 10-30s d'attente (Caddy obtient le certificat Let's Encrypt).
- Suivants : instantané, cadenas vert.

Test API :
```bash
curl https://chess-agent.duckdns.org/api/v1/healthcheck
# → {"status":"ok"}
```

---

## Redéploiement (workflow récurrent)

```bash
ssh <ssh-user>@<vps-ip>
cd ~/apps/chess-agent
bash vps-infra/deploy.sh        # git pull + build + up + healthcheck
```

Équivalent manuel :
```bash
git pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

Pour ne rebuild que le frontend (si seul le front a bougé, gain de temps) :
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build frontend
```

---

## Surveillance ressources

```bash
docker stats --no-stream
```

**Budget RAM attendu** :
- backend : ~200 MB
- frontend : ~30 MB
- milvus : ~1 GB
- etcd, minio : ~150 MB total
- mongo : ~150 MB

**Total chess agent** : ~1.5 GB. Avec Redline AI déjà sur la machine, marge confortable.

### Plan B si OOM

Si la stack consomme >2 GB stable et Hetzner kill des conteneurs :

1. **Quick win** : `docker compose -f docker-compose.yml -f docker-compose.prod.yml restart milvus` libère le cache.
2. **Migration Milvus-Lite** : passer en mode embedded (~100 MB RAM total). 30 min de boulot, à faire seulement si nécessaire.
3. **Upgrade VPS** : Hetzner CX22 → CX32 (8 GB, +€4/mois).

---

## Troubleshooting

### Le certificat HTTPS n'est pas émis
- Vérifier la propagation DNS : `nslookup chess-agent.duckdns.org` doit renvoyer `<vps-ip>`.
- Logs Caddy : `docker logs caddy --tail 50`.
- Attendre 2 min entre l'ajout DNS et le premier accès.

### `502 Bad Gateway` sur `chess-agent.duckdns.org`
- Le conteneur `chess_agent_frontend` n'est pas joignable depuis Caddy.
- Vérifier qu'il est bien sur le réseau `web` : `docker network inspect web | grep chess_agent_frontend`.
- Si absent, c'est que le compose.prod.yml n'a pas été appliqué — rejouer la commande `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build`.

### `503` sur `/api/*`
- Backend down ou pas connecté au réseau `web`.
- `docker compose logs backend --tail 50` → voir l'erreur de lifespan (probable : Milvus pas encore prêt, ou clé API manquante).

### Conflit de nom de container
- Si `chess_agent_backend` est déjà pris par une autre app, renommer dans `docker-compose.yml`. Vérifier d'abord : `docker ps -a | grep chess_agent`.

### Le front ne tape pas le bon backend
- En prod, `environment.production.ts` doit pointer vers `/api/v1` (relatif). Si tu vois des requêtes vers `localhost:8000` dans la console navigateur, c'est que le `fileReplacements` d'`angular.json` n'a pas été appliqué au build → rebuild via `docker compose ... build --no-cache frontend`.

---

## Désinstallation

Pour retirer Chess Agent du VPS sans toucher aux autres apps :

```bash
cd ~/apps/chess-agent
docker compose -f docker-compose.yml -f docker-compose.prod.yml down -v
# -v supprime aussi les volumes (Mongo + Milvus persistants)
```

Retirer le bloc `chess-agent.duckdns.org { ... }` du Caddyfile, puis reload Caddy.

Sur DuckDNS, retirer le sous-domaine `chess`.
