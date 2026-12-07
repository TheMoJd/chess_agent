import chess
import pytest

from app.services.chess_logic import ChessLogicError, list_legal_moves

AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
# Fool's mate: white is checkmated.
FOOLS_MATE = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"
# Black to move, not in check, with no legal move.
STALEMATE = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"


def test_starting_position_has_twenty_moves_in_san():
    result = list_legal_moves(chess.STARTING_FEN)

    assert result["side_to_move"] == "white"
    assert len(result["moves"]) == 20
    assert {"e4", "d4", "Nf3", "Nc3"} <= set(result["moves"])
    assert result["is_check"] is False
    assert result["is_game_over"] is False
    assert result["result"] is None


def test_side_to_move_follows_the_fen():
    result = list_legal_moves(AFTER_E4)

    assert result["side_to_move"] == "black"
    assert "e5" in result["moves"]
    assert "e4" not in result["moves"]


def test_checkmate_reports_result_and_no_moves():
    result = list_legal_moves(FOOLS_MATE)

    assert result["moves"] == []
    assert result["is_check"] is True
    assert result["is_game_over"] is True
    assert result["result"] == "0-1"


def test_stalemate_is_a_draw():
    result = list_legal_moves(STALEMATE)

    assert result["moves"] == []
    assert result["is_check"] is False
    assert result["result"] == "1/2-1/2"


@pytest.mark.parametrize("fen", ["not a fen", "8/8/8/8 w - - 0 1", ""])
def test_invalid_fen_raises_domain_error(fen):
    with pytest.raises(ChessLogicError):
        list_legal_moves(fen)
