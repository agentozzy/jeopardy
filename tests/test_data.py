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
