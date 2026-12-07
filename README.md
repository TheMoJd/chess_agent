# Chess Agent

[![CI](https://github.com/TheMoJd/chess_agent/actions/workflows/ci.yml/badge.svg)](https://github.com/TheMoJd/chess_agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

An AI coach for chess openings. You play moves on a board; a LangGraph agent explains the position by
combining opening theory, Stockfish, a RAG knowledge base and YouTube lessons, and shows its tool calls
live while it reasons.

```mermaid
flowchart LR
    UI["Angular app<br/>board + chat"] -- "SSE /api/v1/chat/stream" --> API["FastAPI"]
    API --> AGENT["LangGraph ReAct agent<br/>(OpenAI tool calling)"]
    AGENT --> T1["opening_theory_lookup<br/>chessdb.cn"]
    AGENT --> T2["list_legal_moves<br/>python-chess"]
    AGENT --> T3["stockfish_evaluate<br/>Stockfish"]
    AGENT --> T4["wikichess_search<br/>Milvus RAG"]
    AGENT --> T5["find_chess_videos<br/>YouTube Data API"]
    API --> MONGO[("MongoDB<br/>users, quotas,<br/>conversation checkpoints")]
```

## Features

- **Agent that cites real moves**: a ReAct agent (LangGraph `create_react_agent`) calls tools instead of
  guessing; `list_legal_moves` guards against hallucinated illegal moves.
- **Live reasoning trace**: tool calls, tool results and answer tokens are streamed to the UI with
  Server-Sent Events.
- **RAG on opening knowledge**: Wikipedia opening articles are chunked, embedded with
  `text-embedding-3-large` and searched in Milvus.
- **Engine and theory**: Stockfish evaluation embedded in the backend image, master moves from chessdb.cn.
- **Accounts and conversations**: email/password sign-up, bcrypt hashes, JWT (HS256), per-user message
  quota, signup rate limit, conversations persisted as LangGraph checkpoints in MongoDB.
- **Secure by default in production**: the backend refuses to start with a weak `JWT_SECRET` when
  `ENVIRONMENT=production`, and datastores publish no port in the production compose file.

## Stack

| Layer | Technologies |
|---|---|
| Agent | LangGraph, LangChain, OpenAI (chat + embeddings) |
| Backend | Python 3.11, FastAPI, Pydantic Settings, python-chess, Stockfish, slowapi |
| Data | Milvus 2.4 (vectors), MongoDB 7 (users, checkpoints) |
| Frontend | Angular 21 (signals), Tailwind CSS, ngx-chess-board, marked |
| Ops | Docker Compose, Caddy reverse proxy on a VPS, GitHub Actions |

## Getting started

Requirements: Docker 24+ with Compose v2, an OpenAI API key, and optionally a YouTube Data API v3 key.

```bash
cp .env.example .env        # then fill OPENAI_API_KEY (and YOUTUBE_API_KEY)
docker compose up --build
```

- Frontend: http://localhost:4200
- API docs (Swagger): http://localhost:8000/docs
- Health check: `curl http://localhost:8000/api/v1/healthcheck`

The RAG collection is empty on a fresh install. Seed it once (fetch, chunk, embed, insert):

```bash
docker compose run --rm -e MILVUS_HOST_OVERRIDE=milvus backend \
  bash -lc "python scripts/fetch_wikichess.py && python scripts/chunk_wikichess.py && python scripts/ingest_chunks.py"
```

Production deployment (Caddy, DuckDNS, MongoDB auth, backups) is documented in [DEPLOY.md](DEPLOY.md)
and scripted in [`vps-infra/`](vps-infra/README.md).

## Development

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
ruff check .
pytest                      # unit tests, no OpenAI / Milvus / MongoDB needed
uvicorn app.main:app --reload

# Frontend
cd frontend
npm ci --legacy-peer-deps   # ngx-chess-board still declares an Angular 13 peer range
npx ng test --watch=false
npm start
```

CI runs ruff and pytest on the backend, and the tests and production build on the frontend.

## Project layout

```
backend/   FastAPI app (api/, agent/, services/, models/), RAG ingestion scripts, tests
frontend/  Angular app (board, chat panel, reasoning trace, auth pages)
docs/      architecture notes (in French)
vps-infra/ deployment runbook and scripts
```

## Limitations

- Proof of concept: desktop layout only, no game mode against the engine, no player profile.
- The RAG corpus is small (18 curated openings from English Wikipedia).
- Answers depend on OpenAI and on chessdb.cn availability; the Lichess opening explorer was unavailable
  when the project was built.
- Test coverage focuses on the chess rules service and authentication; the agent loop and external
  services are validated manually.

## Context

Built as a proof of concept for an OpenClassrooms AI Engineer project: an opening-training assistant
for young players, scoped for a two-week delivery. Detailed design notes (in French) are in
[docs/architecture.md](docs/architecture.md).

## License

[MIT](LICENSE)
