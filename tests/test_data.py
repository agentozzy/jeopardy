import json
import os
import tempfile

import pytest
from app import default_boards, load_boards, save_boards, _is_valid_youtube_url


def test_default_boards_returns_two_boards():
    boards = default_boards()
    assert set(boards.keys()) == {"board1", "board2", "final"}


def test_default_boards_have_five_categories():
    boards = default_boards()
    for board_id in ("board1", "board2"):
        assert len(boards[board_id]["categories"]) == 5


def test_default_boards_have_five_questions_per_category():
    boards = default_boards()
    for board_id in ("board1", "board2"):
        for cat in boards[board_id]["categories"]:
            assert len(cat["questions"]) == 5


def test_board1_point_values():
    boards = default_boards()
    cats = boards["board1"]["categories"]
    expected = [100, 200, 300, 400, 500]
    for cat in cats:
        actual_points = [q["points"] for q in cat["questions"]]
        assert actual_points == expected


def test_board2_point_values():
    boards = default_boards()
    cats = boards["board2"]["categories"]
    expected = [200, 400, 600, 800, 1000]
    for cat in cats:
        actual_points = [q["points"] for q in cat["questions"]]
        assert actual_points == expected


def test_board1_multiplier():
    boards = default_boards()
    assert boards["board1"]["point_multiplier"] == 100


def test_board2_multiplier():
    boards = default_boards()
    assert boards["board2"]["point_multiplier"] == 200


def test_question_ids_are_unique():
    boards = default_boards()
    for board_id, board in boards.items():
        if board_id == "final":  # Skip final, it has different structure
            continue
        ids = [q["id"] for cat in board["categories"] for q in cat["questions"]]
        assert len(ids) == len(set(ids)), f"Duplicate question IDs in {board_id}"


def test_category_ids_are_unique():
    boards = default_boards()
    for board_id, board in boards.items():
        if board_id == "final":  # Skip final, it has different structure
            continue
        ids = [cat["id"] for cat in board["categories"]]
        assert len(ids) == len(set(ids)), f"Duplicate category IDs in {board_id}"


def test_load_save_roundtrip(tmp_path, monkeypatch):
    import app
    test_file = str(tmp_path / "boards.json")
    monkeypatch.setattr(app, "DATA_FILE", test_file)

    original = default_boards()
    save_boards(original)

    loaded = load_boards()
    assert loaded == original


def test_load_creates_file_if_missing(tmp_path, monkeypatch):
    import app
    test_file = str(tmp_path / "boards.json")
    monkeypatch.setattr(app, "DATA_FILE", test_file)

    assert not os.path.exists(test_file)
    boards = load_boards()
    assert os.path.exists(test_file)
    assert set(boards.keys()) == {"board1", "board2", "final"}


def test_save_boards_writes_valid_json(tmp_path, monkeypatch):
    import app
    test_file = str(tmp_path / "boards.json")
    monkeypatch.setattr(app, "DATA_FILE", test_file)

    data = default_boards()
    save_boards(data)

    with open(test_file) as f:
        parsed = json.load(f)
    assert parsed == data


def test_questions_have_required_fields():
    boards = default_boards()
    required = {"id", "points", "question", "answer"}
    for board_id, board in boards.items():
        if board_id == "final":  # Skip final, it has different structure
            continue
        for cat in board["categories"]:
            for q in cat["questions"]:
                assert required.issubset(q.keys()), f"Missing fields in {board_id}/{cat['id']}"


def test_default_questions_have_no_dd_eligible_field():
    """Default questions omit dd_eligible so _pick_daily_doubles treats them all as eligible."""
    boards = default_boards()
    for board_id, board in boards.items():
        if board_id == "final":  # Skip final, it has different structure
            continue
        for cat in board["categories"]:
            for q in cat["questions"]:
                assert "dd_eligible" not in q, (
                    f"dd_eligible should not be present by default in {board_id}/{cat['id']}/{q['id']}"
                )


def test_default_questions_have_empty_audio_link_field():
    boards = default_boards()
    for board_id, board in boards.items():
        if board_id == "final":  # Skip final, it has different structure
            continue
        for cat in board["categories"]:
            for q in cat["questions"]:
                assert "audio_link" in q, f"audio_link missing in {board_id}/{cat['id']}/{q['id']}"
                assert q["audio_link"] == ""


def test_dd_eligible_false_persists_through_save_load(tmp_path, monkeypatch):
    import app
    test_file = str(tmp_path / "boards.json")
    monkeypatch.setattr(app, "DATA_FILE", test_file)

    boards = default_boards()
    boards["board1"]["categories"][0]["questions"][0]["dd_eligible"] = False
    save_boards(boards)

    loaded = load_boards()
    assert loaded["board1"]["categories"][0]["questions"][0]["dd_eligible"] is False


def test_dd_eligible_true_persists_through_save_load(tmp_path, monkeypatch):
    import app
    test_file = str(tmp_path / "boards.json")
    monkeypatch.setattr(app, "DATA_FILE", test_file)

    boards = default_boards()
    boards["board1"]["categories"][1]["questions"][2]["dd_eligible"] = True
    save_boards(boards)

    loaded = load_boards()
    assert loaded["board1"]["categories"][1]["questions"][2]["dd_eligible"] is True


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", True),
        ("https://youtube.com/watch?v=abc123", True),
        ("https://m.youtube.com/watch?v=abc123", True),
        ("https://youtu.be/dQw4w9WgXcQ", True),
        ("https://www.youtube.com/shorts/abc123", True),
        ("https://www.youtube.com/embed/abc123", True),
        ("http://www.youtube.com/watch?v=dQw4w9WgXcQ", False),
        ("http:youtube.com", False),
        ("http://youtube.com", False),
        ("https://www.youtube.com/watch", False),
        ("https://www.youtube.com/watch?v=", False),
        ("https://youtu.be/", False),
        ("https://www.youtube.com/shorts/", False),
        ("https://www.youtube.com/embed/", False),
        ("https://open.spotify.com/track/abc123", False),
        ("https://example.com/watch?v=dQw4w9WgXcQ", False),
        ("not-a-url", False),
        ("", False),
    ],
)
def test_is_valid_youtube_url_examples(url, expected):
    assert _is_valid_youtube_url(url) is expected


# ── Tests for _adjust_score() ────────────────────────────────────────────────

def test_adjust_score_increases_score():
    """Test that _adjust_score correctly increases a player's score."""
    from app import _adjust_score
    sess = {
        "players": {
            "sid1": {"name": "Alice", "score": 100, "active": True},
            "sid2": {"name": "Bob", "score": 200, "active": True}
        }
    }
    _adjust_score(sess, "Alice", 50)
    assert sess["players"]["sid1"]["score"] == 150
    assert sess["players"]["sid2"]["score"] == 200  # unchanged


def test_adjust_score_decreases_score():
    """Test that _adjust_score correctly decreases a player's score."""
    from app import _adjust_score
    sess = {
        "players": {
            "sid1": {"name": "Alice", "score": 100, "active": True},
            "sid2": {"name": "Bob", "score": 200, "active": True}
        }
    }
    _adjust_score(sess, "Bob", -75)
    assert sess["players"]["sid1"]["score"] == 100  # unchanged
    assert sess["players"]["sid2"]["score"] == 125


def test_adjust_score_nonexistent_player():
    """Test that _adjust_score handles nonexistent player gracefully."""
    from app import _adjust_score
    sess = {
        "players": {
            "sid1": {"name": "Alice", "score": 100, "active": True}
        }
    }
    # Should not raise error, just returns without modifying anything
    _adjust_score(sess, "Charlie", 50)
    assert sess["players"]["sid1"]["score"] == 100


def test_adjust_score_can_make_negative():
    """Test that _adjust_score can make scores negative."""
    from app import _adjust_score
    sess = {
        "players": {
            "sid1": {"name": "Alice", "score": 50, "active": True}
        }
    }
    _adjust_score(sess, "Alice", -100)
    assert sess["players"]["sid1"]["score"] == -50


# ── Tests for _sanitize_board_audio_links() ──────────────────────────────────

def test_sanitize_board_audio_links_keeps_valid_youtube():
    """Test that valid YouTube URLs are preserved."""
    from app import _sanitize_board_audio_links
    board = {
        "categories": [
            {
                "questions": [
                    {"audio_link": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
                    {"audio_link": "https://youtu.be/abc123"}
                ]
            }
        ]
    }
    _sanitize_board_audio_links(board)
    assert board["categories"][0]["questions"][0]["audio_link"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert board["categories"][0]["questions"][1]["audio_link"] == "https://youtu.be/abc123"


def test_sanitize_board_audio_links_removes_invalid():
    """Test that invalid URLs are removed."""
    from app import _sanitize_board_audio_links
    board = {
        "categories": [
            {
                "questions": [
                    {"audio_link": "http://www.youtube.com/watch?v=test"},  # http not https
                    {"audio_link": "not-a-url"},
                    {"audio_link": "https://spotify.com/track/123"}
                ]
            }
        ]
    }
    _sanitize_board_audio_links(board)
    assert board["categories"][0]["questions"][0]["audio_link"] == ""
    assert board["categories"][0]["questions"][1]["audio_link"] == ""
    assert board["categories"][0]["questions"][2]["audio_link"] == ""


def test_sanitize_board_audio_links_handles_empty():
    """Test that empty audio_link values are preserved as empty."""
    from app import _sanitize_board_audio_links
    board = {
        "categories": [
            {
                "questions": [
                    {"audio_link": ""},
                    {"audio_link": "   "},  # whitespace only
                    {}  # missing audio_link key
                ]
            }
        ]
    }
    _sanitize_board_audio_links(board)
    assert board["categories"][0]["questions"][0]["audio_link"] == ""
    assert board["categories"][0]["questions"][1]["audio_link"] == ""
    assert board["categories"][0]["questions"][2]["audio_link"] == ""


def test_sanitize_board_audio_links_handles_none():
    """Test that None audio_link values are converted to empty string."""
    from app import _sanitize_board_audio_links
    board = {
        "categories": [
            {
                "questions": [
                    {"audio_link": None}
                ]
            }
        ]
    }
    _sanitize_board_audio_links(board)
    assert board["categories"][0]["questions"][0]["audio_link"] == ""


def test_sanitize_board_audio_links_empty_board():
    """Test that empty boards don't cause errors."""
    from app import _sanitize_board_audio_links
    board = {"categories": []}
    _sanitize_board_audio_links(board)
    assert board["categories"] == []


# ── Tests for _gen_code() ─────────────────────────────────────────────────────

def test_gen_code_returns_six_uppercase_letters():
    """Test that _gen_code returns 6 uppercase letters."""
    from app import _gen_code
    code = _gen_code()
    assert len(code) == 6
    assert code.isupper()
    assert code.isalpha()


def test_gen_code_returns_unique_codes():
    """Test that _gen_code returns unique codes."""
    from app import _gen_code
    codes = {_gen_code() for _ in range(100)}
    # Should get at least 95 unique codes out of 100 (very high probability)
    assert len(codes) >= 95


def test_gen_code_avoids_existing_sessions():
    """Test that _gen_code doesn't return codes already in sessions."""
    from app import _gen_code, sessions
    # Fill sessions with some codes
    existing_codes = ['AAAAAA', 'BBBBBB', 'CCCCCC']
    for code in existing_codes:
        sessions[code] = {"dummy": "session"}
    
    # Generate new code
    new_code = _gen_code()
    
    # Should not be any of the existing codes
    assert new_code not in existing_codes
    
    # Clean up
    for code in existing_codes:
        sessions.pop(code, None)


# ── Tests for _session_players_list() ────────────────────────────────────────

def test_session_players_list_returns_all_players():
    """Test that _session_players_list returns all players with correct structure."""
    from app import _session_players_list
    sess = {
        "players": {
            "sid1": {"name": "Alice", "score": 100, "active": True, "half_rtt": 0.05},
            "sid2": {"name": "Bob", "score": 200, "active": False, "half_rtt": 0.03}
        }
    }
    result = _session_players_list(sess)
    
    assert len(result) == 2
    assert {"name": "Alice", "score": 100, "active": True} in result
    assert {"name": "Bob", "score": 200, "active": False} in result


def test_session_players_list_empty_session():
    """Test that _session_players_list handles empty sessions."""
    from app import _session_players_list
    sess = {"players": {}}
    result = _session_players_list(sess)
    assert result == []


def test_session_players_list_filters_extra_fields():
    """Test that only name, score, and active are included."""
    from app import _session_players_list
    sess = {
        "players": {
            "sid1": {
                "name": "Alice", 
                "score": 100, 
                "active": True, 
                "half_rtt": 0.05,  # Should not be in output
                "extra_field": "value"  # Should not be in output
            }
        }
    }
    result = _session_players_list(sess)
    
    assert len(result) == 1
    assert result[0] == {"name": "Alice", "score": 100, "active": True}
    assert "half_rtt" not in result[0]
    assert "extra_field" not in result[0]


# ── Tests for _scores_list() ──────────────────────────────────────────────────

def test_scores_list_returns_sorted_descending():
    """Test that _scores_list returns scores sorted by score descending."""
    from app import _scores_list
    sess = {
        "players": {
            "sid1": {"name": "Alice", "score": 100, "active": True},
            "sid2": {"name": "Bob", "score": 300, "active": True},
            "sid3": {"name": "Charlie", "score": 200, "active": False}
        }
    }
    result = _scores_list(sess)
    
    assert len(result) == 3
    assert result[0] == {"name": "Bob", "score": 300}
    assert result[1] == {"name": "Charlie", "score": 200}
    assert result[2] == {"name": "Alice", "score": 100}


def test_scores_list_includes_inactive_players():
    """Test that _scores_list includes inactive players."""
    from app import _scores_list
    sess = {
        "players": {
            "sid1": {"name": "Alice", "score": 100, "active": False}
        }
    }
    result = _scores_list(sess)
    
    assert len(result) == 1
    assert result[0] == {"name": "Alice", "score": 100}


def test_scores_list_handles_negative_scores():
    """Test that _scores_list correctly sorts negative scores."""
    from app import _scores_list
    sess = {
        "players": {
            "sid1": {"name": "Alice", "score": -50, "active": True},
            "sid2": {"name": "Bob", "score": 100, "active": True},
            "sid3": {"name": "Charlie", "score": -100, "active": True}
        }
    }
    result = _scores_list(sess)
    
    assert result[0] == {"name": "Bob", "score": 100}
    assert result[1] == {"name": "Alice", "score": -50}
    assert result[2] == {"name": "Charlie", "score": -100}


def test_scores_list_empty_session():
    """Test that _scores_list handles empty sessions."""
    from app import _scores_list
    sess = {"players": {}}
    result = _scores_list(sess)
    assert result == []
