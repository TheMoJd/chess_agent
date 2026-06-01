# vps-infra — Kit de déploiement Chess Agent

Runbook **autoritatif** pour déployer Chess Agent sur le VPS Hetzner derrière le
Caddy global. C'est la référence ; [`../DEPLOY.md`](../DEPLOY.md) renvoie ici.

## Comment ça s'articule avec ton VPS

Ton VPS héberge déjà plusieurs apps derrière **un seul Caddy** (repo séparé
[`TheMoJd/vps-infra`](https://github.com/TheMoJd/vps-infra), cloné dans
`~/apps/infra/caddy/`). Convention :

- **aucune app n'expose de ports** — Caddy gère 80/443 et route **par domaine** ;
- **chaque app rejoint le réseau Docker partagé `web`** ;
- on ajoute **un bloc** au `Caddyfile` global par app ;
- les secrets (`.env`) **restent sur le VPS**, jamais commités.

Chess Agent suit cette convention : son [`../docker-compose.prod.yml`](../docker-compose.prod.yml)
retire les ports et branche backend + frontend sur le réseau `web`. Caddy route
`chess-agent.duckdns.org/api/*` → backend, le reste → frontend Angular.

```
Internet → Caddy global (80/443, HTTPS auto)
            ├─ <other-app>.duckdns.org      → Redline AI
            └─ chess-agent.duckdns.org          → Chess Agent
                   ├─ /api/*, /docs       → chess_agent_backend:8000
                   └─ /                    → chess_agent_frontend:80
                          │ réseau interne chess_net
                          └─ milvus · mongo · etcd · minio
```

## Contenu du kit

| Fichier | Rôle |
|---------|------|
| `README.md` | Ce runbook |
| `caddy-snippet.Caddyfile` | Bloc `chess-agent.duckdns.org` à coller dans le Caddyfile **global** |
| `seed-milvus.sh` | **One-time** : ingère le corpus Wikichess dans Milvus |
| `deploy.sh` | **Récurrent** : git pull + build + up + healthcheck |

---

## Déploiement initial (one-time)

### 1. DNS — DuckDNS

Sur [duckdns.org](https://www.duckdns.org), ajouter le sous-domaine `chess` →
`<vps-ip>`. Vérifier la propagation (~1-2 min) :

```bash
nslookup chess-agent.duckdns.org   # doit renvoyer <vps-ip>
```

### 2. Caddy global — ajouter la route

Sur ton PC, dans le repo **`vps-infra`** (séparé), coller le contenu de
[`caddy-snippet.Caddyfile`](caddy-snippet.Caddyfile) à la fin de
`caddy/Caddyfile`, puis commit + push.

Sur le VPS :

```bash
cd ~/apps/infra
git pull
cd caddy
docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile
```

> Le réseau `web` existe déjà (Redline AI l'utilise). Sinon : `docker network create web`.

### 3. Cloner l'app sur le VPS

```bash
ssh <ssh-user>@<vps-ip>
cd ~/apps
git clone git@github.com:TheMoJd/<repo-chess-agent>.git chess-agent
cd chess-agent
```

### 4. Configurer le `.env` de prod

```bash
cp .env.example .env
nano .env
```

Remplir / vérifier au minimum :

```env
ENVIRONMENT=production
OPENAI_API_KEY=sk-…            # ta vraie clé OpenAI
YOUTUBE_API_KEY=…              # ta clé YouTube Data API v3
JWT_SECRET=<openssl rand -hex 32>   # >= 32 chars, sinon le backend REFUSE de démarrer (fail-closed)
OPENAI_CHAT_MODEL=…            # vérifie que le nom de modèle est valide pour ta clé
                               # (le .env.example contient "gpt-5.5" — corrige si besoin)
```

⚠️ **Ne PAS** définir `MILVUS_HOST_OVERRIDE` ni `MONGO_HOST_OVERRIDE` : ce sont des
réglages de dev local hors Docker. En prod, `MILVUS_HOST=milvus` et
`MONGO_HOST=mongo` (les defaults) sont corrects (DNS interne Docker).

Générer un secret JWT solide :

```bash
openssl rand -hex 32
```

### 5. Ingérer le corpus Wikichess (one-time)

```bash
bash vps-infra/seed-milvus.sh
```

Démarre Milvus, attend qu'il soit healthy, puis régénère et ingère ~83 chunks
(fetch Wikipedia → chunk → embeddings OpenAI → Milvus). Coût OpenAI négligeable.
La collection persiste dans le volume `milvus_data`.

> Pourquoi un script et pas `docker compose exec` ? Le backend crash-loop tant
> que la collection est absente, donc `exec` est impossible au 1er déploiement.
> Le script passe par un conteneur éphémère (`run --rm`) et force
> `MILVUS_HOST_OVERRIDE=milvus` pour que l'ingestion atteigne Milvus.

### 6. Déployer la stack complète

```bash
bash vps-infra/deploy.sh
```

### 7. Filet de sécurité RAM (recommandé sur CX22 4 GB)

Redline AI (~1.2 GB) + Chess Agent (~1.5 GB pic, Milvus ≈ 1 GB) ≈ 2.7 GB. La marge
est fine. Créer un swapfile de 2 GB si absent :

```bash
if ! swapon --show | grep -q /swapfile; then
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi
swapon --show
```

---

## Mises à jour (récurrent)

```bash
ssh <ssh-user>@<vps-ip>
cd ~/apps/chess-agent
bash vps-infra/deploy.sh
```

Si seul le code Caddy a changé : `git pull` dans `~/apps/infra` + `caddy reload`
(voir étape 2). Pas besoin de redéployer l'app.

---

## Vérification (end-to-end)

```bash
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.prod.yml"

$COMPOSE ps                                    # tout Up, milvus = healthy
$COMPOSE logs backend | grep "Lifespan startup"  # "Milvus (83 entités) … prêts"
docker network inspect web | grep chess_agent  # backend + frontend sur le réseau web

curl https://chess-agent.duckdns.org/api/v1/healthcheck
# → {"status":"ok"}

curl "https://chess-agent.duckdns.org/api/v1/vector-search?q=Sicilian+Defence&top_k=3"
# → résultats RAG (valide que Milvus est peuplé)

docker stats --no-stream                        # RAM totale VPS < ~3.5 GB
```

Dans le navigateur : ouvrir `https://chess-agent.duckdns.org`, jouer un coup → l'agent
réagit dans le panneau de droite, le texte **streame token par token** (valide
`flush_interval -1` côté Caddy).

---

## Troubleshooting

| Symptôme | Cause probable | Solution |
|----------|----------------|----------|
| `502 Bad Gateway` | conteneur pas sur le réseau `web` | `docker network inspect web \| grep chess_agent` ; rejouer `deploy.sh` |
| `503` sur `/api/*` | backend down / Milvus pas prêt | `$COMPOSE logs --tail 50 backend` ; patienter le cold start (~2 min) |
| Backend crash-loop, log `Collection Milvus 'wikichess_chunks' absente` | corpus jamais ingéré | lancer `bash vps-infra/seed-milvus.sh` |
| Backend refuse de démarrer, log JWT | `JWT_SECRET` faible/placeholder en prod | mettre un secret >= 32 chars (`openssl rand -hex 32`) |
| Ingestion : `OPENAI_API_KEY missing or placeholder` | clé absente du `.env` | renseigner `OPENAI_API_KEY` |
| Ingestion ne joint pas Milvus | `MILVUS_HOST_OVERRIDE` non passé | utiliser `seed-milvus.sh` (qui force `=milvus`) |
| Cert HTTPS non émis | DNS pas propagé / rate-limit Let's Encrypt | `nslookup chess-agent.duckdns.org` ; ne pas relancer Caddy en boucle |
| Le front tape `localhost:8000` | build sans `--configuration production` | rebuild : `$COMPOSE build --no-cache frontend` |
| OOM / conteneurs killés | RAM saturée | `$COMPOSE restart milvus` ; sinon Milvus-Lite ou upgrade CX32 |

## Désinstallation

```bash
cd ~/apps/chess-agent
docker compose -f docker-compose.yml -f docker-compose.prod.yml down -v   # -v = supprime aussi les volumes (Milvus + Mongo)
```

Retirer le bloc `chess-agent.duckdns.org` du Caddyfile global + reload Caddy, puis
supprimer le sous-domaine `chess` sur DuckDNS.
