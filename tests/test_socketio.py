import json
import time
import pytest
import app as flask_app
from app import app, socketio, sessions, default_boards


@pytest.fixture(autouse=True)
def clear_sessions():
    """Clear in-memory sessions before each test."""
    sessions.clear()
    yield
    sessions.clear()


@pytest.fixture
def host():
    """A connected SocketIO test client acting as host."""
    app.config['TESTING'] = True
    client = socketio.test_client(app)
    yield client
    client.disconnect()


@pytest.fixture
def host_with_session(host):
    """Host that has already created a session."""
    board = default_boards()['board1']
    host.emit('host_create_session', {'board': board, 'board_id': 'board1'})
    received = host.get_received()
    event = next(e for e in received if e['name'] == 'session_created')
    code = event['args'][0]['code']
    return host, code


def make_player(code, name):
    """Connect a new player, join a session, return (client, code)."""
    client = socketio.test_client(app)
    client.emit('player_join', {'code': code, 'name': name})
    return client


# ── Session creation ──────────────────────────────────────────────────────────

def test_host_create_session_returns_code(host):
    board = default_boards()['board1']
    host.emit('host_create_session', {'board': board, 'board_id': 'board1'})
    received = host.get_received()
    event = next((e for e in received if e['name'] == 'session_created'), None)
    assert event is not None
    code = event['args'][0]['code']
    assert len(code) == 6
    assert code.isupper()
    assert code in sessions


def test_host_create_session_stores_board(host):
    board = default_boards()['board1']
    host.emit('host_create_session', {'board': board, 'board_id': 'board1'})
    received = host.get_received()
    code = next(e for e in received if e['name'] == 'session_created')['args'][0]['code']
    assert sessions[code]['board'] == board
    assert sessions[code]['phase'] == 'lobby'


def test_session_code_is_unique(host):
    board = default_boards()['board1']
    host.emit('host_create_session', {'board': board, 'board_id': 'board1'})
    host.get_received()
    host.emit('host_create_session', {'board': board, 'board_id': 'board1'})
    received = host.get_received()
    code2 = next(e for e in received if e['name'] == 'session_created')['args'][0]['code']
    assert len(sessions) == 2
    assert code2 in sessions


# ── Player join ───────────────────────────────────────────────────────────────

def test_player_join_valid(host_with_session):
    _, code = host_with_session
    player = make_player(code, 'Alice')
    received = player.get_received()
    event = next((e for e in received if e['name'] == 'join_confirmed'), None)
    assert event is not None
    assert event['args'][0]['name'] == 'Alice'
    player.disconnect()


def test_player_join_invalid_code(host):
    player = socketio.test_client(app)
    player.emit('player_join', {'code': 'XXXXXX', 'name': 'Alice'})
    received = player.get_received()
    event = next((e for e in received if e['name'] == 'error'), None)
    assert event is not None
    player.disconnect()


def test_player_join_empty_name(host_with_session):
    _, code = host_with_session
    player = socketio.test_client(app)
    player.emit('player_join', {'code': code, 'name': ''})
    received = player.get_received()
    event = next((e for e in received if e['name'] == 'error'), None)
    assert event is not None
    player.disconnect()


def test_player_join_after_game_started_fails(host_with_session):
    host, code = host_with_session
    host.emit('host_start_game', {'code': code})
    host.get_received()
    player = socketio.test_client(app)
    player.emit('player_join', {'code': code, 'name': 'Latecomer'})
    received = player.get_received()
    event = next((e for e in received if e['name'] == 'error'), None)
    assert event is not None
    player.disconnect()


# ── Game flow ─────────────────────────────────────────────────────────────────

def test_host_start_game_changes_phase(host_with_session):
    _, code = host_with_session
    assert sessions[code]['phase'] == 'lobby'
    host_with_session[0].emit('host_start_game', {'code': code})
    assert sessions[code]['phase'] == 'game'


def test_host_reveal_tile_sets_active(host_with_session):
    host, code = host_with_session
    host.emit('host_start_game', {'code': code})
    host.get_received()
    host.emit('host_reveal_tile', {'code': code, 'question_id': 'q-0-0'})
    assert sessions[code]['active_tile'] == 'q-0-0'


def test_host_mark_used_clears_active(host_with_session):
    host, code = host_with_session
    host.emit('host_start_game', {'code': code})
    host.get_received()
    host.emit('host_reveal_tile', {'code': code, 'question_id': 'q-0-0'})
    host.get_received()
    host.emit('host_mark_used', {'code': code, 'question_id': 'q-0-0'})
    assert sessions[code]['active_tile'] is None
    assert 'q-0-0' in sessions[code]['used_tiles']


# ── Buzz ─────────────────────────────────────────────────────────────────────

def test_buzz_ordering(host_with_session):
    host, code = host_with_session
    p1 = make_player(code, 'Alice')
    p1.get_received()
    p2 = make_player(code, 'Bob')
    p2.get_received()

    sessions[code]['active_tile'] = 'q-0-0'

    p1.emit('buzz', {'code': code})
    p2.emit('buzz', {'code': code})

    queue = sessions[code]['buzz_queue']
    assert queue[0]['name'] == 'Alice'
    assert queue[1]['name'] == 'Bob'

    p1.disconnect()
    p2.disconnect()


def test_buzz_no_duplicate(host_with_session):
    _, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    sessions[code]['active_tile'] = 'q-0-0'
    p.emit('buzz', {'code': code})
    p.emit('buzz', {'code': code})
    assert len(sessions[code]['buzz_queue']) == 1
    p.disconnect()


def test_clear_buzz(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    sessions[code]['active_tile'] = 'q-0-0'
    p.emit('buzz', {'code': code})
    host.get_received()
    host.emit('host_clear_buzz', {'code': code})
    assert sessions[code]['buzz_queue'] == []
    p.disconnect()


# ── Scoring ──────────────────────────────────────────────────────────────────

def _get_score(code, name):
    for p in sessions[code]['players'].values():
        if p['name'] == name:
            return p['score']
    return None


def test_score_correct(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 200})
    assert _get_score(code, 'Alice') == 200
    p.disconnect()


def test_score_wrong_deducts(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 300})
    host.emit('host_score_wrong', {'code': code, 'player_name': 'Alice', 'points': 200})
    assert _get_score(code, 'Alice') == 100
    p.disconnect()


def test_score_can_go_negative(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_score_wrong', {'code': code, 'player_name': 'Alice', 'points': 500})
    assert _get_score(code, 'Alice') == -500
    p.disconnect()


# ── Final Jeopardy ───────────────────────────────────────────────────────────

def test_start_final_changes_phase(host_with_session):
    host, code = host_with_session
    host.emit('host_start_final', {'code': code, 'category': 'Science'})
    assert sessions[code]['phase'] == 'final_jeopardy'
    assert sessions[code]['final']['category'] == 'Science'


def test_submit_wager_capped_at_score(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    # Give Alice 300 points
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 300})
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p.emit('submit_wager', {'code': code, 'amount': 9999})
    # Wager should be capped at 300
    assert sessions[code]['final']['wagers'].get('Alice') == 300
    p.disconnect()


def test_submit_wager_minimum_zero(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p.emit('submit_wager', {'code': code, 'amount': -50})
    assert sessions[code]['final']['wagers'].get('Alice') == 0
    p.disconnect()


def test_final_correct_adds_wager(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 500})
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p.emit('submit_wager', {'code': code, 'amount': 200})
    sessions[code]['final']['answers']['Alice'] = 'Test answer'
    host.emit('host_final_correct', {'code': code, 'player_name': 'Alice'})
    assert _get_score(code, 'Alice') == 700  # 500 + 200
    p.disconnect()


def test_final_wrong_deducts_wager(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 500})
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p.emit('submit_wager', {'code': code, 'amount': 300})
    sessions[code]['final']['answers']['Alice'] = 'Wrong answer'
    host.emit('host_final_wrong', {'code': code, 'player_name': 'Alice'})
    assert _get_score(code, 'Alice') == 200  # 500 - 300
    p.disconnect()


def test_end_game_changes_phase(host_with_session):
    host, code = host_with_session
    host.emit('host_end_game', {'code': code})
    assert sessions[code]['phase'] == 'ended'


# ── Round transitions ─────────────────────────────────────────────────────────

def test_session_has_both_boards(host_with_session):
    _, code = host_with_session
    assert 'boards' in sessions[code]
    assert 'board1' in sessions[code]['boards']
    assert 'board2' in sessions[code]['boards']
    assert sessions[code]['round'] == 1


def test_round_complete_emitted_after_all_tiles_used(host_with_session):
    host, code = host_with_session
    host.emit('host_start_game', {'code': code})
    host.get_received()
    board = sessions[code]['board']
    all_ids = [q['id'] for cat in board['categories'] for q in cat['questions']]
    # Mark all but last tile used
    for qid in all_ids[:-1]:
        sessions[code]['used_tiles'].add(qid)
    sessions[code]['active_tile'] = all_ids[-1]
    host.emit('host_mark_used', {'code': code, 'question_id': all_ids[-1]})
    received = host.get_received()
    event = next((e for e in received if e['name'] == 'round_complete'), None)
    assert event is not None
    assert event['args'][0]['round'] == 1


def test_host_next_round_changes_board(host_with_session):
    host, code = host_with_session
    host.emit('host_start_game', {'code': code})
    host.get_received()
    host.emit('host_next_round', {'code': code})
    assert sessions[code]['round'] == 2
    assert sessions[code]['board'] == sessions[code]['boards']['board2']
    assert len(sessions[code]['used_tiles']) == 0


def test_host_next_round_emits_round_changed(host_with_session):
    host, code = host_with_session
    host.emit('host_next_round', {'code': code})
    received = host.get_received()
    event = next((e for e in received if e['name'] == 'round_changed'), None)
    assert event is not None
    assert event['args'][0]['round'] == 2


def test_host_remove_buzzer_pops_first(host_with_session):
    host, code = host_with_session
    p1 = make_player(code, 'Alice')
    p1.get_received()
    p2 = make_player(code, 'Bob')
    p2.get_received()
    sessions[code]['active_tile'] = 'q-0-0'
    p1.emit('buzz', {'code': code})
    p2.emit('buzz', {'code': code})
    assert sessions[code]['buzz_queue'][0]['name'] == 'Alice'
    host.emit('host_remove_buzzer', {'code': code})
    assert len(sessions[code]['buzz_queue']) == 1
    assert sessions[code]['buzz_queue'][0]['name'] == 'Bob'
    p1.disconnect()
    p2.disconnect()


# ── RTT / ping-pong ───────────────────────────────────────────────────────────

def test_ping_check_sent_on_join(host_with_session):
    """Player should receive a ping_check event immediately after joining."""
    _, code = host_with_session
    p = make_player(code, 'Alice')
    received = p.get_received()
    ping = next((e for e in received if e['name'] == 'ping_check'), None)
    assert ping is not None
    assert 't' in ping['args'][0]
    p.disconnect()


def test_pong_check_updates_half_rtt(host_with_session):
    """Emitting pong_check should store half the round-trip time on the player."""
    _, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    # Simulate a 100ms round-trip by sending a timestamp 100ms in the past
    fake_sent_at = time.time() - 0.1
    p.emit('pong_check', {'t': fake_sent_at})
    half_rtt = next(
        pl['half_rtt']
        for pl in sessions[code]['players'].values()
        if pl['name'] == 'Alice'
    )
    # half_rtt should be ~50ms; allow generous tolerance for test runner overhead
    assert 0.04 < half_rtt < 0.5
    p.disconnect()


def test_buzz_rtt_compensation_reorders_queue(host_with_session):
    """A player with high latency who arrives 2nd should rank 1st if their
    estimated click time (arrival - half_rtt) is earlier."""
    _, code = host_with_session
    p1 = make_player(code, 'Alice')
    p1.get_received()
    p2 = make_player(code, 'Bob')
    p2.get_received()

    # Alice has negligible latency; Bob is 10 seconds away (exaggerated for determinism)
    for pl in sessions[code]['players'].values():
        if pl['name'] == 'Alice':
            pl['half_rtt'] = 0.0
        elif pl['name'] == 'Bob':
            pl['half_rtt'] = 10.0

    sessions[code]['active_tile'] = 'q-0-0'

    # Alice arrives first at the server, then Bob — but Bob's estimated click
    # time is (now - 10s), far earlier than Alice's (now - 0s), so Bob wins
    p1.emit('buzz', {'code': code})
    p2.emit('buzz', {'code': code})

    queue = sessions[code]['buzz_queue']
    assert queue[0]['name'] == 'Bob'
    assert queue[1]['name'] == 'Alice'

    p1.disconnect()
    p2.disconnect()


# ── Daily Double ──────────────────────────────────────────────────────────────

@pytest.fixture
def host_with_round2_session(host):
    """Host with session switched to round 2 (board2 active, daily_doubles assigned)."""
    boards = default_boards()
    host.emit('host_create_session', {'boards': boards})
    received = host.get_received()
    code = next(e for e in received if e['name'] == 'session_created')['args'][0]['code']
    # Add a player before the game starts so scoring tests work
    p = socketio.test_client(app)
    p.emit('player_join', {'code': code, 'name': 'Alice'})
    p.get_received()
    host.emit('host_start_game', {'code': code})
    host.get_received()
    host.emit('host_next_round', {'code': code})
    host.get_received()
    yield host, code
    p.disconnect()


def test_daily_doubles_assigned_on_round2(host_with_round2_session):
    _, code = host_with_round2_session
    sess = sessions[code]
    assert len(sess['daily_doubles']) == 2
    all_ids = {q['id'] for cat in sess['board']['categories'] for q in cat['questions']}
    assert sess['daily_doubles'].issubset(all_ids)


def test_daily_double_assigned_in_round1(host):
    boards = default_boards()
    host.emit('host_create_session', {'boards': boards})
    received = host.get_received()
    code = next(e for e in received if e['name'] == 'session_created')['args'][0]['code']
    # No DDs before game starts
    assert len(sessions[code].get('daily_doubles', set())) == 0
    p = socketio.test_client(app)
    p.emit('player_join', {'code': code, 'name': 'Alice'})
    p.get_received()
    host.emit('host_start_game', {'code': code})
    host.get_received()
    # Exactly 1 DD after game starts in round 1
    assert len(sessions[code]['daily_doubles']) == 1
    all_ids = {q['id'] for cat in sessions[code]['board']['categories'] for q in cat['questions']}
    assert sessions[code]['daily_doubles'].issubset(all_ids)
    p.disconnect()


def test_dd_tile_emits_daily_double_revealed(host_with_round2_session):
    host, code = host_with_round2_session
    dd_qid = next(iter(sessions[code]['daily_doubles']))
    host.emit('host_reveal_tile', {'code': code, 'question_id': dd_qid})
    received = host.get_received()
    dd_event = next((e for e in received if e['name'] == 'daily_double_revealed'), None)
    tile_event = next((e for e in received if e['name'] == 'tile_revealed'), None)
    assert dd_event is not None
    assert tile_event is None
    assert dd_event['args'][0]['question_id'] == dd_qid


def test_non_dd_tile_emits_tile_revealed(host_with_round2_session):
    host, code = host_with_round2_session
    all_ids = [q['id'] for cat in sessions[code]['board']['categories'] for q in cat['questions']]
    non_dd_qid = next(qid for qid in all_ids if qid not in sessions[code]['daily_doubles'])
    host.emit('host_reveal_tile', {'code': code, 'question_id': non_dd_qid})
    received = host.get_received()
    tile_event = next((e for e in received if e['name'] == 'tile_revealed'), None)
    assert tile_event is not None
    assert 'audio_link' in tile_event['args'][0]
    assert next((e for e in received if e['name'] == 'daily_double_revealed'), None) is None


def test_last_correct_sid_updated_on_correct_answer(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 200})
    alice_sid = next(sid for sid, pl in sessions[code]['players'].items() if pl['name'] == 'Alice')
    assert sessions[code]['last_correct_sid'] == alice_sid
    p.disconnect()


def test_dd_eligible_player_is_last_correct(host_with_round2_session):
    host, code = host_with_round2_session
    host.get_received()
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 400})
    host.get_received()
    dd_qid = next(iter(sessions[code]['daily_doubles']))
    host.emit('host_reveal_tile', {'code': code, 'question_id': dd_qid})
    received = host.get_received()
    dd_event = next(e for e in received if e['name'] == 'daily_double_revealed')
    assert dd_event['args'][0]['eligible_player'] == 'Alice'


def test_dd_eligible_player_is_none_when_no_correct_yet(host_with_round2_session):
    host, code = host_with_round2_session
    dd_qid = next(iter(sessions[code]['daily_doubles']))
    host.emit('host_reveal_tile', {'code': code, 'question_id': dd_qid})
    received = host.get_received()
    dd_event = next(e for e in received if e['name'] == 'daily_double_revealed')
    assert dd_event['args'][0]['eligible_player'] is None


def test_dd_wager_minimum_5(host_with_round2_session):
    host, code = host_with_round2_session
    host.get_received()
    sessions[code]['active_tile'] = next(iter(sessions[code]['daily_doubles']))
    host.emit('host_dd_set_wager', {'code': code, 'player_name': 'Alice', 'wager': 0})
    host.get_received()
    assert sessions[code]['dd_state']['wager'] == 5


def test_dd_wager_capped_at_max_cap_when_score_low(host_with_round2_session):
    host, code = host_with_round2_session
    host.get_received()
    # Alice has score 0 — round 2 cap is €2000
    sessions[code]['active_tile'] = next(iter(sessions[code]['daily_doubles']))
    host.emit('host_dd_set_wager', {'code': code, 'player_name': 'Alice', 'wager': 9999})
    host.get_received()
    assert sessions[code]['dd_state']['wager'] == 2000


def test_dd_wager_can_exceed_cap_when_score_higher(host_with_round2_session):
    host, code = host_with_round2_session
    host.get_received()
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 3000})
    host.get_received()
    sessions[code]['active_tile'] = next(iter(sessions[code]['daily_doubles']))
    host.emit('host_dd_set_wager', {'code': code, 'player_name': 'Alice', 'wager': 2800})
    host.get_received()
    assert sessions[code]['dd_state']['wager'] == 2800  # within max(2000, 3000) = 3000


def test_dd_wager_negative_score_uses_flat_cap(host_with_round2_session):
    host, code = host_with_round2_session
    host.get_received()
    host.emit('host_score_wrong', {'code': code, 'player_name': 'Alice', 'points': 500})
    host.get_received()
    sessions[code]['active_tile'] = next(iter(sessions[code]['daily_doubles']))
    host.emit('host_dd_set_wager', {'code': code, 'player_name': 'Alice', 'wager': 9999})
    host.get_received()
    assert sessions[code]['dd_state']['wager'] == 2000  # flat cap, negative score ignored


# ── restore_state on host rejoin ──────────────────────────────────────────────

def test_host_join_room_emits_restore_state(host_with_session):
    host, code = host_with_session
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next((e for e in received if e['name'] == 'restore_state'), None)
    assert event is not None


def test_restore_state_phase_is_lobby_initially(host_with_session):
    host, code = host_with_session
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next(e for e in received if e['name'] == 'restore_state')
    assert event['args'][0]['phase'] == 'lobby'


def test_restore_state_phase_reflects_final_jeopardy(host_with_session):
    host, code = host_with_session
    host.emit('host_start_final', {'code': code, 'category': 'History'})
    host.get_received()
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next(e for e in received if e['name'] == 'restore_state')
    assert event['args'][0]['phase'] == 'final_jeopardy'


def test_restore_state_contains_final_category(host_with_session):
    host, code = host_with_session
    host.emit('host_start_final', {'code': code, 'category': 'Science'})
    host.get_received()
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next(e for e in received if e['name'] == 'restore_state')
    assert event['args'][0]['final']['category'] == 'Science'


def test_restore_state_contains_final_question(host_with_session):
    host, code = host_with_session
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    host.emit('host_reveal_final_question', {'code': code, 'question': 'What is 2+2?'})
    host.get_received()
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next(e for e in received if e['name'] == 'restore_state')
    assert event['args'][0]['final']['question'] == 'What is 2+2?'


def test_restore_state_contains_wager_lists(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 400})
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p.emit('submit_wager', {'code': code, 'amount': 200})
    host.get_received()
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next(e for e in received if e['name'] == 'restore_state')
    final = event['args'][0]['final']
    assert 'Alice' in final['wagers']
    assert final['wager_map']['Alice'] == 200
    p.disconnect()


def test_restore_state_contains_answer_lists(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p.emit('submit_final_answer', {'code': code, 'answer': 'Paris'})
    host.get_received()
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next(e for e in received if e['name'] == 'restore_state')
    final = event['args'][0]['final']
    assert 'Alice' in final['answers']
    assert final['answer_map']['Alice'] == 'Paris'
    p.disconnect()


def test_restore_state_contains_revealed_list(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    sessions[code]['final']['answers']['Alice'] = 'Rome'
    sessions[code]['final']['wagers']['Alice'] = 100
    host.emit('host_reveal_final_answer', {'code': code, 'player_name': 'Alice'})
    host.get_received()
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next(e for e in received if e['name'] == 'restore_state')
    assert 'Alice' in event['args'][0]['final']['revealed']
    p.disconnect()


def test_restore_state_phase_reflects_ended(host_with_session):
    host, code = host_with_session
    host.emit('host_end_game', {'code': code})
    host.get_received()
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next(e for e in received if e['name'] == 'restore_state')
    assert event['args'][0]['phase'] == 'ended'


# ── final_setup preservation ──────────────────────────────────────────────────

def test_final_setup_stored_on_session_creation():
    app.config['TESTING'] = True
    host = socketio.test_client(app)
    boards = default_boards()
    setup = {'category': 'Potent Potables', 'question': 'This drink…', 'answer': 'Beer'}
    host.emit('host_create_session', {'boards': boards, 'final_setup': setup})
    received = host.get_received()
    code = next(e for e in received if e['name'] == 'session_created')['args'][0]['code']
    assert sessions[code]['final_setup'] == setup
    host.disconnect()


def test_final_setup_emitted_on_host_join_room(host_with_session):
    host, code = host_with_session
    sessions[code]['final_setup'] = {'category': 'Art', 'question': 'Q?', 'answer': 'A'}
    host.emit('host_join_room', {'code': code})
    received = host.get_received()
    event = next((e for e in received if e['name'] == 'final_setup'), None)
    assert event is not None
    assert event['args'][0]['category'] == 'Art'


def test_final_setup_default_when_not_provided():
    app.config['TESTING'] = True
    host = socketio.test_client(app)
    boards = default_boards()
    host.emit('host_create_session', {'boards': boards})
    received = host.get_received()
    code = next(e for e in received if e['name'] == 'session_created')['args'][0]['code']
    setup = sessions[code]['final_setup']
    assert setup['category'] == 'Final Jeopardy'
    assert setup['question'] == ''
    assert setup['answer'] == ''
    host.disconnect()


# ── host_reveal_final_question ────────────────────────────────────────────────

def test_reveal_final_question_stores_text(host_with_session):
    host, code = host_with_session
    host.emit('host_reveal_final_question', {'code': code, 'question': 'What year?'})
    assert sessions[code]['final']['question'] == 'What year?'


def test_reveal_final_question_empty_string_allowed(host_with_session):
    host, code = host_with_session
    host.emit('host_reveal_final_question', {'code': code, 'question': ''})
    assert sessions[code]['final']['question'] == ''


def test_reveal_final_question_emits_event(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_reveal_final_question', {'code': code, 'question': 'Who invented…?'})
    received = p.get_received()
    event = next((e for e in received if e['name'] == 'final_question_revealed'), None)
    assert event is not None
    assert event['args'][0]['question'] == 'Who invented…?'
    p.disconnect()


# ── submit_wager / all_wagers_in ──────────────────────────────────────────────

def test_all_wagers_in_fires_when_all_eligible_wager(host_with_session):
    host, code = host_with_session
    p1 = make_player(code, 'Alice')
    p1.get_received()
    p2 = make_player(code, 'Bob')
    p2.get_received()
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p1.emit('submit_wager', {'code': code, 'amount': 0})
    # Should not fire yet
    events_so_far = host.get_received()
    assert not any(e['name'] == 'all_wagers_in' for e in events_so_far)
    p2.emit('submit_wager', {'code': code, 'amount': 0})
    events_now = host.get_received()
    assert any(e['name'] == 'all_wagers_in' for e in events_now)
    p1.disconnect()
    p2.disconnect()


def test_all_wagers_in_excludes_negative_score_players(host_with_session):
    host, code = host_with_session
    p1 = make_player(code, 'Alice')
    p1.get_received()
    p2 = make_player(code, 'Bob')
    p2.get_received()
    host.get_received()
    # Give Bob a negative score — he should be excluded from the wager requirement
    host.emit('host_score_wrong', {'code': code, 'player_name': 'Bob', 'points': 100})
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p1.emit('submit_wager', {'code': code, 'amount': 0})
    events = host.get_received()
    # Alice alone should be enough to trigger all_wagers_in since Bob is ineligible
    assert any(e['name'] == 'all_wagers_in' for e in events)
    p1.disconnect()
    p2.disconnect()


def test_wager_locked_sent_to_player(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.emit('host_score_correct', {'code': code, 'player_name': 'Alice', 'points': 500})
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p.emit('submit_wager', {'code': code, 'amount': 300})
    received = p.get_received()
    event = next((e for e in received if e['name'] == 'wager_locked'), None)
    assert event is not None
    assert event['args'][0]['amount'] == 300
    p.disconnect()


# ── submit_final_answer / all_answers_in ──────────────────────────────────────

def test_all_answers_in_fires_when_all_eligible_answer(host_with_session):
    host, code = host_with_session
    p1 = make_player(code, 'Alice')
    p1.get_received()
    p2 = make_player(code, 'Bob')
    p2.get_received()
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p1.emit('submit_final_answer', {'code': code, 'answer': 'Paris'})
    events_so_far = host.get_received()
    assert not any(e['name'] == 'all_answers_in' for e in events_so_far)
    p2.emit('submit_final_answer', {'code': code, 'answer': 'London'})
    events_now = host.get_received()
    assert any(e['name'] == 'all_answers_in' for e in events_now)
    p1.disconnect()
    p2.disconnect()


def test_final_answer_submitted_event_sent_to_host(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p.emit('submit_final_answer', {'code': code, 'answer': 'Berlin'})
    received = host.get_received()
    event = next((e for e in received if e['name'] == 'final_answer_submitted'), None)
    assert event is not None
    assert event['args'][0]['name'] == 'Alice'
    p.disconnect()


def test_all_answers_in_excludes_negative_score_players(host_with_session):
    host, code = host_with_session
    p1 = make_player(code, 'Alice')
    p1.get_received()
    p2 = make_player(code, 'Bob')
    p2.get_received()
    host.get_received()
    host.emit('host_score_wrong', {'code': code, 'player_name': 'Bob', 'points': 100})
    host.get_received()
    host.emit('host_start_final', {'code': code, 'category': 'Test'})
    host.get_received()
    p1.emit('submit_final_answer', {'code': code, 'answer': 'Tokyo'})
    events = host.get_received()
    assert any(e['name'] == 'all_answers_in' for e in events)
    p1.disconnect()
    p2.disconnect()


# ── host_reveal_final_answer ──────────────────────────────────────────────────

def test_reveal_final_answer_appends_to_revealed(host_with_session):
    host, code = host_with_session
    sessions[code]['final']['answers']['Alice'] = 'Everest'
    sessions[code]['final']['wagers']['Alice'] = 150
    host.emit('host_reveal_final_answer', {'code': code, 'player_name': 'Alice'})
    assert 'Alice' in sessions[code]['final']['revealed']


def test_reveal_final_answer_emits_correct_data(host_with_session):
    host, code = host_with_session
    p = make_player(code, 'Alice')
    p.get_received()
    host.get_received()
    sessions[code]['final']['answers']['Alice'] = 'Everest'
    sessions[code]['final']['wagers']['Alice'] = 250
    host.emit('host_reveal_final_answer', {'code': code, 'player_name': 'Alice'})
    received = host.get_received()
    event = next((e for e in received if e['name'] == 'final_answer_revealed'), None)
    assert event is not None
    args = event['args'][0]
    assert args['name'] == 'Alice'
    assert args['answer'] == 'Everest'
    assert args['wager'] == 250
    p.disconnect()


def test_reveal_final_answer_missing_answer_defaults_empty(host_with_session):
    host, code = host_with_session
    # No answer submitted — should default to empty string, not crash
    host.emit('host_reveal_final_answer', {'code': code, 'player_name': 'Alice'})
    received = host.get_received()
    event = next((e for e in received if e['name'] == 'final_answer_revealed'), None)
    assert event is not None
    assert event['args'][0]['answer'] == ''
    assert event['args'][0]['wager'] == 0

