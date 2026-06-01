"""Schémas Pydantic pour la liste et la rehydratation des conversations.

Une "conversation" = un thread LangGraph (clé `thread_id = user.id:session_id`).
La collection Mongo `conversations` ne stocke que les MÉTADONNÉES (titre, dernier
FEN, dates) — le CONTENU (messages + tool calls) reste dans les checkpoints
LangGraph, reconstruit à la volée via `agent.aget_state()`.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.chat import ToolCallTrace


class ConversationSummary(BaseModel):
    """Item de la liste affichée dans la sidebar."""

    session_id: str = Field(..., description="UUID généré côté front, sert de thread_id.")
    title: str = Field(..., description="Titre auto-dérivé du premier message.")
    last_fen: str | None = Field(
        None, description="Dernière position jouée — pour replacer l'échiquier au switch."
    )
    updated_at: datetime = Field(..., description="Dernière activité (tri desc dans la liste).")


class HistoryMessage(BaseModel):
    """Un message d'affichage reconstruit depuis l'historique LangGraph.

    On ne distingue que user/assistant : les ToolMessage sont fusionnés dans
    le `tool_calls` du message assistant qui les a déclenchés (= reasoning trace).
    """

    role: Literal["user", "assistant"]
    text: str
    tool_calls: list[ToolCallTrace] = Field(default_factory=list)


class ConversationMessages(BaseModel):
    """Réponse de rehydratation d'une conversation (chat + dernière position)."""

    session_id: str
    last_fen: str | None = None
    messages: list[HistoryMessage] = Field(default_factory=list)
