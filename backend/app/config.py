import logging
from typing import Literal
from urllib.parse import quote_plus

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Secrets JWT publiquement connus (placeholders du repo) → interdits en prod.
_INSECURE_JWT_SECRETS = frozenset({"", "change-me-in-prod"})
# Longueur minimale d'une clé HS256 : le secret doit avoir au moins autant
# d'entropie que la sortie du hash (256 bits). `openssl rand -hex 32` → 64 chars.
_MIN_JWT_SECRET_LEN = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Mode de déploiement. En "production" les garde-fous de sécurité sont
    # stricts (fail-closed) ; en "development" on tolère les valeurs par défaut
    # mais on alerte. Piloté par la variable d'env ENVIRONMENT.
    ENVIRONMENT: Literal["development", "production"] = "development"

    BACKEND_PORT: int = 8000
    STOCKFISH_PATH: str = "/usr/games/stockfish"

    # Sources de théorie d'ouvertures
    CHESSDB_BASE: str = "https://www.chessdb.cn"
    LICHESS_EXPLORER_BASE: str = "https://explorer.lichess.ovh"

    HTTP_TIMEOUT_SECONDS: float = 10.0
    LOG_LEVEL: str = "INFO"

    # Milvus
    MILVUS_HOST: str = "milvus"
    MILVUS_PORT: int = 19530
    MILVUS_COLLECTION: str = "wikichess_chunks"
    # Override pour le dev local hors Docker : MILVUS_HOST_OVERRIDE=localhost
    # (le service `milvus` n'existe en DNS que sur le réseau Docker `chess_net`).
    MILVUS_HOST_OVERRIDE: str | None = None

    @property
    def milvus_host(self) -> str:
        """Hostname Milvus effectif (override > config)."""
        return self.MILVUS_HOST_OVERRIDE or self.MILVUS_HOST

    # OpenAI
    OPENAI_API_KEY: str = ""
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-large"
    OPENAI_EMBEDDING_DIM: int = 3072
    OPENAI_CHAT_MODEL: str = "gpt-4o-mini"
    OPENAI_CHAT_TEMPERATURE: float = 0.3

    # YouTube Data API v3
    YOUTUBE_API_KEY: str = ""
    YOUTUBE_API_BASE: str = "https://www.googleapis.com/youtube/v3"

    # MongoDB (LangGraph checkpoints + users auth)
    MONGO_HOST: str = "mongo"
    MONGO_PORT: int = 27017
    MONGO_DB: str = "chess_agent"
    MONGO_HOST_OVERRIDE: str | None = None  # dev local hors Docker → "localhost"
    # Auth MongoDB : si renseignés, l'URI inclut les identifiants root. Vides =
    # pas d'auth (toléré en dev local seulement). Ces mêmes variables servent
    # à initialiser l'utilisateur root du conteneur (MONGO_INITDB_ROOT_* dans
    # docker-compose.yml) → une seule source de vérité dans .env.
    MONGO_USER: str = ""
    MONGO_PASSWORD: str = ""

    @property
    def mongo_uri(self) -> str:
        host = self.MONGO_HOST_OVERRIDE or self.MONGO_HOST
        if self.MONGO_USER and self.MONGO_PASSWORD:
            # quote_plus : un mdp avec @ : / # casserait l'URI sinon.
            # authSource=admin : le user root vit dans la base `admin`.
            user = quote_plus(self.MONGO_USER)
            pwd = quote_plus(self.MONGO_PASSWORD)
            return f"mongodb://{user}:{pwd}@{host}:{self.MONGO_PORT}/?authSource=admin"
        return f"mongodb://{host}:{self.MONGO_PORT}"

    # Auth (JWT email/password) + quota par compte
    # JWT_SECRET DOIT être override en prod via .env (génération : openssl rand -hex 32).
    # La valeur par défaut "change-me-in-prod" sert au dev local uniquement.
    JWT_SECRET: str = "change-me-in-prod"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 jours

    # Quota total fixe par utilisateur (à vie, pas de reset auto).
    # Reset manuel via Mongo : db.users.updateOne({email}, {$set: {messages_used: 0}}).
    MESSAGE_QUOTA_PER_USER: int = 50

    # Rate-limit slowapi sur /auth/signup uniquement, syntaxe "<count>/<period>".
    SIGNUP_RATE_LIMIT: str = "5/hour"

    @model_validator(mode="after")
    def _enforce_secure_jwt_secret(self) -> "Settings":
        """Fail-closed : refuse de démarrer avec un JWT_SECRET faible en prod.

        HS256 est symétrique → le MÊME secret signe et vérifie les tokens. Un
        secret par défaut/connu/trop court permet à un attaquant de forger un
        token valide pour n'importe quel `sub` (= usurpation totale d'un compte
        + contournement du quota). On élève donc le risque de "mauvaise config
        silencieuse" à un échec de démarrage explicite.

        - production : tout secret faible (placeholder, vide, < 32 chars) →
          ValueError → l'app NE DÉMARRE PAS. Impossible de shipper la faille.
        - development : on laisse passer (confort docker compose local) mais on
          loggue un warning visible à chaque boot.

        Ce validator tourne à l'instanciation de Settings (import du module),
        donc il couvre TOUS les points d'entrée : uvicorn, scripts, tests.
        """
        secret = self.JWT_SECRET
        is_weak = (
            secret in _INSECURE_JWT_SECRETS or len(secret) < _MIN_JWT_SECRET_LEN
        )
        if not is_weak:
            return self

        if self.ENVIRONMENT == "production":
            raise ValueError(
                "JWT_SECRET non sécurisé (placeholder par défaut, vide, ou "
                f"< {_MIN_JWT_SECRET_LEN} caractères) alors que "
                "ENVIRONMENT=production. Génère une clé forte avec "
                "`openssl rand -hex 32` et renseigne-la dans .env. "
                "Démarrage refusé (fail-closed)."
            )

        logger.warning(
            "JWT_SECRET faible détecté (ENVIRONMENT=development). "
            "Acceptable en local UNIQUEMENT. Avant tout déploiement : génère "
            "`openssl rand -hex 32` et passe ENVIRONMENT=production."
        )
        return self


settings = Settings()
