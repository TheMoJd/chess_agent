"""Routes /api/v1/conversations — liste et rehydratation des conversations.

Lecture seule (PAS de `consume_quota` : lister/relire ne coûte aucun token).
La liste vient de la collection Mongo `conversations` ; le contenu d'une
conversation est reconstruit depuis les checkpoints LangGraph via
`agent.aget_state()`.
"""
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.api.chat import _thread_id
from app.api.deps import get_current_user, get_db
from app.models.conversation import (
    ConversationMessages,
    ConversationSummary,
    HistoryMessage,
)
from app.models.chat import ToolCallTrace
from app.models.user import UserPublic

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["Conversations"])

# Une ligne de tag de contexte : `[user_color: black]`, `[Current board FEN: ...]`.
# Injectée par chat._build_user_message ; on la retire à l'affichage.
_TAG_LINE = re.compile(r"^\[[^\]]*\]\s*$")


def _strip_context_tags(content: str) -> str:
    """Retire les lignes de tags `[...]` de tête + la ligne vide séparatrice.

    Le HumanMessage persisté commence par `[user_color: ...]\\n[Current board
    FEN: ...]\\n\\n<message réel>`. On ne veut afficher que le message réel.
    Les lignes vides INTERNES au message sont préservées (on s'arrête à la
    première ligne de vrai contenu).
    """
    lines = content.split("\n")
    i = 0
    while i < len(lines) and (_TAG_LINE.match(lines[i]) or lines[i].strip() == ""):
        i += 1
    return "\n".join(lines[i:]).strip()


def _history_to_front_messages(messages: list[BaseMessage]) -> list[HistoryMessage]:
    """Reconstruit la liste d'affichage (user/assistant) depuis l'historique brut.

    Séquence type d'un tour ReAct :
        Human → AI(tool_calls) → Tool → AI(tool_calls) → Tool → AI(content final)
    On regroupe les tool_calls + leurs résultats dans le message assistant qui
    porte la réponse finale (= reasoning trace affichée sous la bulle).
    """
    result: list[HistoryMessage] = []
    pending_order: list[ToolCallTrace] = []
    pending_by_id: dict[str, ToolCallTrace] = {}

    for msg in messages:
        if isinstance(msg, HumanMessage):
            text = msg.content if isinstance(msg.content, str) else str(msg.content)
            result.append(
                HistoryMessage(role="user", text=_strip_context_tags(text))
            )
        elif isinstance(msg, AIMessage):
            if msg.tool_calls:
                for tc in msg.tool_calls:
                    trace = ToolCallTrace(name=tc["name"], args=tc["args"], result="")
                    pending_order.append(trace)
                    pending_by_id[tc["id"]] = trace
            else:
                text = msg.content if isinstance(msg.content, str) else str(msg.content)
                result.append(
                    HistoryMessage(role="assistant", text=text, tool_calls=pending_order)
                )
                pending_order = []
                pending_by_id = {}
        elif isinstance(msg, ToolMessage):
            trace = pending_by_id.get(msg.tool_call_id)
            if trace is not None:
                trace.result = (
                    msg.content if isinstance(msg.content, str) else str(msg.content)
                )

    # Tour interrompu (tool calls sans réponse finale) → on flush quand même
    # pour ne pas perdre la reasoning trace déjà produite.
    if pending_order:
        result.append(
            HistoryMessage(role="assistant", text="", tool_calls=pending_order)
        )

    return result


@router.get("/conversations", response_model=list[ConversationSummary])
async def list_conversations(
    user: UserPublic = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> list[ConversationSummary]:
    """Liste les conversations de l'utilisateur, plus récente en premier."""
    cursor = db.conversations.find({"user_id": user.id}).sort("updated_at", -1)
    docs = await cursor.to_list(length=200)
    return [
        ConversationSummary(
            session_id=d["session_id"],
            title=d.get("title", "Conversation"),
            last_fen=d.get("last_fen"),
            updated_at=d["updated_at"],
        )
        for d in docs
    ]


@router.get(
    "/conversations/{session_id}/messages", response_model=ConversationMessages
)
async def get_conversation_messages(
    session_id: str,
    request: Request,
    user: UserPublic = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> ConversationMessages:
    """Rehydrate une conversation : messages reconstruits + dernière position.

    Double barrière anti-IDOR : (1) check d'ownership sur `conversations`,
    (2) thread_id namespacé par user.id — un session_id appartenant à un autre
    user ne matche ni l'un ni l'autre.
    """
    conv = await db.conversations.find_one(
        {"user_id": user.id, "session_id": session_id}
    )
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation introuvable"
        )

    agent = request.app.state.agent
    config = {"configurable": {"thread_id": _thread_id(user, session_id)}}
    try:
        state = await agent.aget_state(config)
        raw_messages = state.values.get("messages", []) if state else []
    except Exception:
        logger.exception(
            "aget_state failed for user=%s session=%s", user.id, session_id
        )
        raw_messages = []

    return ConversationMessages(
        session_id=session_id,
        last_fen=conv.get("last_fen"),
        messages=_history_to_front_messages(raw_messages),
    )
