import asyncio
from datetime import datetime, timezone

import pytest
from bson import ObjectId
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.deps import get_current_user
from app.config import Settings, settings
from app.services.auth import (
    JWTError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

STRONG_SECRET = "a" * 64


# --- Password hashing -------------------------------------------------------


def test_hash_is_salted_and_verifiable():
    first = hash_password("correct horse battery")
    second = hash_password("correct horse battery")

    assert first != second  # random salt
    assert "correct horse battery" not in first
    assert verify_password("correct horse battery", first)
    assert not verify_password("wrong password", first)


def test_verify_password_never_raises_on_malformed_hash():
    assert verify_password("anything", "not-a-bcrypt-hash") is False


# --- JWT --------------------------------------------------------------------


def test_token_round_trip_keeps_subject_and_email():
    token = create_access_token(sub="abc123", email="player@example.com")
    payload = decode_access_token(token)

    assert payload["sub"] == "abc123"
    assert payload["email"] == "player@example.com"
    assert payload["exp"] > payload["iat"]


def test_tampered_token_is_rejected():
    token = create_access_token(sub="abc123", email="player@example.com")
    header, body, signature = token.split(".")
    forged = ".".join([header, body, signature[::-1]])

    with pytest.raises(JWTError):
        decode_access_token(forged)


def test_token_signed_with_another_secret_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "JWT_SECRET", STRONG_SECRET)
    token = create_access_token(sub="abc123", email="player@example.com")
    monkeypatch.setattr(settings, "JWT_SECRET", "b" * 64)

    with pytest.raises(JWTError):
        decode_access_token(token)


def test_expired_token_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "JWT_EXPIRE_MINUTES", -1)
    token = create_access_token(sub="abc123", email="player@example.com")

    with pytest.raises(JWTError):
        decode_access_token(token)


# --- Fail-closed JWT secret in production -----------------------------------


@pytest.mark.parametrize("secret", ["change-me-in-prod", "", "too-short"])
def test_production_refuses_weak_jwt_secret(secret):
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, ENVIRONMENT="production", JWT_SECRET=secret)


def test_production_accepts_strong_jwt_secret():
    config = Settings(_env_file=None, ENVIRONMENT="production", JWT_SECRET=STRONG_SECRET)
    assert config.ENVIRONMENT == "production"


def test_development_tolerates_default_secret():
    config = Settings(_env_file=None, ENVIRONMENT="development")
    assert config.JWT_SECRET == "change-me-in-prod"


# --- get_current_user dependency ---------------------------------------------


class _FakeUsers:
    def __init__(self, docs):
        self._docs = docs

    async def find_one(self, query):
        for doc in self._docs:
            if doc["_id"] == query["_id"] and doc.get("is_active") == query["is_active"]:
                return doc
        return None


class _FakeDB:
    def __init__(self, docs):
        self.users = _FakeUsers(docs)


def _user_doc(**overrides):
    doc = {
        "_id": ObjectId(),
        "email": "player@example.com",
        "messages_used": 3,
        "quota": 50,
        "is_active": True,
        "created_at": datetime.now(timezone.utc),
        "password_hash": "never-exposed",
    }
    doc.update(overrides)
    return doc


def _resolve(token, docs):
    return asyncio.run(get_current_user(token=token, db=_FakeDB(docs)))


def test_valid_token_returns_public_user_without_hash():
    doc = _user_doc()
    token = create_access_token(sub=str(doc["_id"]), email=doc["email"])

    user = _resolve(token, [doc])

    assert user.id == str(doc["_id"])
    assert user.email == doc["email"]
    assert user.messages_used == 3
    assert "password_hash" not in user.model_dump()


@pytest.mark.parametrize(
    "token_factory",
    [
        pytest.param(lambda doc: "garbage", id="malformed-token"),
        pytest.param(lambda doc: create_access_token(sub="not-an-object-id", email="x@y.z"), id="bad-subject"),
        pytest.param(lambda doc: create_access_token(sub=str(ObjectId()), email="x@y.z"), id="unknown-user"),
    ],
)
def test_invalid_credentials_give_401(token_factory):
    doc = _user_doc()

    with pytest.raises(HTTPException) as exc_info:
        _resolve(token_factory(doc), [doc])

    assert exc_info.value.status_code == 401
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}


def test_inactive_user_gets_401():
    doc = _user_doc(is_active=False)
    token = create_access_token(sub=str(doc["_id"]), email=doc["email"])

    with pytest.raises(HTTPException) as exc_info:
        _resolve(token, [doc])

    assert exc_info.value.status_code == 401
