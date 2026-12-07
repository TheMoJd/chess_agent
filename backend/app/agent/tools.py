"""Outils LangGraph pour l'agent tuteur d'échecs.

Chaque tool est un wrapper *fin* autour d'un service existant. Le naming est
**capacité-first** (cf. CLAUDE.md) : pas de mention de la source dans le nom,
sauf pour Stockfish (devenu terme générique chez les joueurs).

Principe d'erreur :
    Les tools ne lèvent PAS d'exception — ils renvoient les erreurs en JSON.
    Raison : LangGraph propage les exceptions et stoppe l'agent. En renvoyant
    {"error": "..."} le LLM peut décider de retry, basculer sur un autre tool,
    ou présenter une excuse à l'utilisateur. C'est la robustesse agentique.
"""
import json
import logging

import httpx
from langchain_core.tools import BaseTool, tool
from openai import AsyncOpenAI
from pymilvus import Collection

from app.services.chess_logic import (
    ChessLogicError,
)
from app.services.chess_logic import (
    list_legal_moves as fetch_legal_moves,
)
from app.services.chessdb import ChessDBError, fetch_opening_moves
from app.services.stockfish_engine import StockfishError, evaluate_position
from app.services.wikichess import WikichessSearchError, search_chunks
from app.services.youtube import YouTubeError, search_videos

logger = logging.getLogger(__name__)


def _err(message: str) -> str:
    """Format JSON d'une erreur retournée au LLM."""
    return json.dumps({"error": message}, ensure_ascii=False)


def build_tools(
    *,
    milvus_collection: Collection,
    openai_client: AsyncOpenAI,
    http_client: httpx.AsyncClient,
) -> list[BaseTool]:
    """Construit la liste des 4 tools en capturant les dépendances via closure.

    Pattern factory : l'agent reçoit des tools prêts à l'emploi, sans connaître
    Milvus, OpenAI ou httpx. Testable en injectant des mocks à la place.

    Returns:
        Liste des 4 BaseTool LangChain, dans l'ordre d'usage pédagogique attendu
        (theory → engine → context → resources).
    """

    @tool
    async def opening_theory_lookup(fen: str) -> str:
        """Look up master-level theoretical moves for a position (opening database).

        CORE — Moves strong players have historically chosen in THIS exact
        position, with win/draw/loss stats. The canonical source for the book move.

        WHEN TO USE — Call this FIRST for ANY message about a move or position.
        Do NOT use for: conceptual "why" questions (use wikichess_search), or to
        check an arbitrary move's legality (use list_legal_moves).

        HOW — Queries an external master-games database (chessdb.cn), keyed by FEN.

        LIMITATIONS — Only covers positions still in the opening book; deep, rare
        or middlegame positions return an EMPTY 'moves' list. Gives statistics,
        never the ideas behind the moves.

        RELATIONSHIPS — Empty 'moves' => off-theory: fall back to
        stockfish_evaluate. Non-empty => pair with wikichess_search for the
        narrative behind the stats.

        Args:
            fen: position in FEN, e.g.
                "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1".

        Returns:
            JSON with: source, moves (list of {uci, san, score_centipawns, rank,
            note, winrate}), opening_name, eco.
        """
        try:
            result = await fetch_opening_moves(fen)
        except ChessDBError as exc:
            logger.warning("opening_theory_lookup failed for fen=%r: %s", fen, exc)
            return _err(f"Theory lookup failed: {exc}")
        except Exception as exc:
            logger.exception("opening_theory_lookup unexpected error fen=%r", fen)
            return _err(f"Theory lookup unavailable ({type(exc).__name__}).")
        return json.dumps(result, ensure_ascii=False, default=str)

    @tool
    async def list_legal_moves(fen: str) -> str:
        """List ALL legal moves in a position, in international SAN (rules engine).

        CORE — The exhaustive set of legal moves for the side to move. The
        ground-truth legality oracle.

        WHEN TO USE — As a GUARDRAIL before citing ANY move (yours, the opponent's,
        a "typical reply") that did NOT come from opening_theory_lookup.moves[] or
        stockfish_evaluate.best_move_san. If a move isn't in this list it's illegal
        — say so honestly instead of inventing.
        Do NOT use it to rank or evaluate moves (use stockfish_evaluate); it tells
        you what's legal, not what's good.

        HOW — Computed locally with python-chess from the FEN (no network, instant).

        LIMITATIONS — Pure legality only: no evaluation, no ordering, no opening
        context. Can be a long list in open positions.

        RELATIONSHIPS — The safety net behind opening_theory_lookup and
        stockfish_evaluate: verify any move those two didn't already vouch for.

        Args:
            fen: position in FEN, e.g.
                "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1".

        Returns:
            JSON with: side_to_move, moves (SAN list), is_check, is_game_over,
            result.
        """
        try:
            result = fetch_legal_moves(fen)
        except ChessLogicError as exc:
            logger.warning("list_legal_moves failed for fen=%r: %s", fen, exc)
            return _err(f"Legal-moves listing failed: {exc}")
        except Exception as exc:
            logger.exception("list_legal_moves unexpected error fen=%r", fen)
            return _err(f"Legal-moves unavailable ({type(exc).__name__}).")
        return json.dumps(result, ensure_ascii=False, default=str)

    @tool
    async def stockfish_evaluate(fen: str) -> str:
        """Get the engine's best move and centipawn evaluation (Stockfish).

        CORE — Stockfish's objective best move and numeric assessment of a position.

        WHEN TO USE — When the position is OFF theory (opening_theory_lookup
        returned an empty 'moves' list), or when you explicitly need the engine's
        objective verdict (e.g. "is my position better?"). Translate the raw
        numbers into pedagogical language — never dump centipawns as-is.
        Do NOT call it FIRST on an in-theory opening position (start with
        opening_theory_lookup; the book is more instructive than a cold engine line).

        HOW — Runs the Stockfish UCI engine on the FEN to a fixed search depth.

        LIMITATIONS — Gives the "objectively best" move, not the most instructive
        one, and no narrative. A single line, not a plan.

        RELATIONSHIPS — The fallback when opening_theory_lookup is empty. Moves it
        returns are already legal; for moves NOT from here, use list_legal_moves.

        Args:
            fen: position in FEN, e.g.
                "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3".

        Returns:
            JSON with: best_move_uci, best_move_san, score_centipawns (POV white,
            negative = black winning), mate_in (None unless forced mate), depth.
        """
        try:
            result = await evaluate_position(fen)
        except StockfishError as exc:
            logger.warning("stockfish_evaluate failed for fen=%r: %s", fen, exc)
            return _err(f"Stockfish evaluation failed: {exc}")
        except Exception as exc:
            # Filet de sécurité : toute exception non prévue (NotImplementedError
            # côté event loop, OSError, etc.) doit rester DANS le tool. Sinon
            # LangGraph la décore avec son "Please fix your mistakes" qui finit
            # affiché à l'utilisateur — mauvaise expérience.
            logger.exception("stockfish_evaluate unexpected error fen=%r", fen)
            return _err(f"Stockfish unavailable ({type(exc).__name__}).")
        return json.dumps(result, ensure_ascii=False, default=str)

    @tool
    async def wikichess_search(query: str) -> str:
        """Search semantic chess knowledge for context on openings, plans, concepts.

        CORE — The most relevant passages explaining an opening's history, typical
        pawn structures, strategic ideas and plans. Your NARRATIVE source.

        WHEN TO USE — When the user wants to UNDERSTAND a position/opening (the
        "why"), or to enrich move advice with ideas. Call it right after
        opening_theory_lookup when the position is in book.
        Do NOT use it to find or validate concrete moves (use
        opening_theory_lookup / stockfish_evaluate / list_legal_moves).

        HOW — Semantic (vector) search: embeds the query with OpenAI and matches it
        against a Milvus index of Wikipedia opening articles. Top 5 chunks.

        LIMITATIONS — The corpus only covers ~17 major openings (Italian, Sicilian,
        Ruy Lopez, etc.) — niche lines may return nothing. Returns prose, never moves.

        RELATIONSHIPS — Pairs with opening_theory_lookup (stats + narrative = a good
        coaching answer). Empty 'hits' => rephrase once; if still empty, coach from
        general principles without mentioning the gap.

        Args:
            query: free-form text, preferably English, e.g. "Sicilian Najdorf plans",
                "Italian Game main ideas".

        Returns:
            JSON with: query, hits (list of {opening_name, section, text,
            source_url, score}).
        """
        try:
            chunks = await search_chunks(
                query, milvus_collection, openai_client, top_k=5
            )
        except WikichessSearchError as exc:
            logger.warning("wikichess_search failed for query=%r: %s", query, exc)
            return _err(f"Knowledge search failed: {exc}")
        except Exception as exc:
            logger.exception("wikichess_search unexpected error query=%r", query)
            return _err(f"Knowledge search unavailable ({type(exc).__name__}).")
        return json.dumps(
            {"query": query, "hits": [h.model_dump() for h in chunks]},
            ensure_ascii=False,
            default=str,
        )

    @tool
    async def find_chess_videos(opening_name: str) -> str:
        """Find YouTube tutorial videos for a named chess opening (YouTube Data API v3).

        CORE — Up to 3 relevant tutorial videos for a given opening name.

        WHEN TO USE — ONLY when the user explicitly asks for a video/lesson/
        resource, or accepts your offer of one. NEVER proactively, NEVER on every
        move — the user is playing on the board, not browsing YouTube.
        Do NOT pass a FEN — this tool needs a human-readable opening name.

        HOW — Enriches 'opening_name' into a search query, then calls the YouTube API.

        LIMITATIONS — Max 3 results. The free API quota is small (~100 searches/day
        TOTAL); calling it needlessly exhausts it for everyone — be sparing.

        RELATIONSHIPS — Get a reliable 'opening_name' from opening_theory_lookup
        first. If it errors or returns nothing, keep coaching without a video —
        never block on it.

        Args:
            opening_name: literal opening name, e.g. "Italian Game", "Sicilian Defence".

        Returns:
            JSON with: opening_name, query (server-enriched), items (list of
            {video_id, title, channel_title, description, url, thumbnail_url,
            published_at}).
        """
        try:
            query, items = await search_videos(
                opening_name, http_client, max_results=3
            )
        except YouTubeError as exc:
            logger.warning(
                "find_chess_videos failed for opening=%r: %s", opening_name, exc
            )
            return _err(f"Video search failed: {exc}")
        except Exception as exc:
            logger.exception(
                "find_chess_videos unexpected error opening=%r", opening_name
            )
            return _err(f"Video search unavailable ({type(exc).__name__}).")
        return json.dumps(
            {
                "opening_name": opening_name,
                "query": query,
                "items": [v.model_dump() for v in items],
            },
            ensure_ascii=False,
            default=str,
        )

    return [
        opening_theory_lookup,
        list_legal_moves,
        stockfish_evaluate,
        wikichess_search,
        find_chess_videos,
    ]
