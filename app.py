import json
import os
import random
import string
import time
import hashlib
import zipfile
import io
from urllib.parse import urlparse, parse_qs

from gevent import monkey
monkey.patch_all()

from flask import Flask, render_template, request, jsonify, abort, redirect, url_for, send_from_directory, send_file
from flask_socketio import SocketIO, emit, join_room
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-change-in-prod')
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads')
app.config['MAX_CONTENT_LENGTH'] = 20 * 1024 * 1024  # 20 MB hard limit
ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'svg', 'webp', 'avif'}
socketio = SocketIO(app, async_mode='gevent', cors_allowed_origins='*')

# Ensure uploads dir exists on startup
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "boards.json")

# ── In-memory session store ──────────────────────────────────────────────────
# WARNING: cleared on server restart.
sessions: dict = {}


# ── Board data helpers ───────────────────────────────────────────────────────

def default_boards():
    boards = {}
    for board_num, multiplier in [("board1", 100), ("board2", 200)]:
        label = "Board 1" if board_num == "board1" else "Board 2"
        categories = []
        for cat_idx in range(5):
            questions = []
            for q_idx in range(5):
                points = multiplier * (q_idx + 1)
                questions.append({
                    "id": f"q-{cat_idx}-{q_idx}",
                    "points": points,
                    "question": "",
                    "answer": "",
                    "audio_link": ""
                })
            categories.append({
                "id": f"cat-{cat_idx}",
                "title": f"Category {cat_idx + 1}",
                "questions": questions
            })
        boards[board_num] = {
            "label": label,
            "point_multiplier": multiplier,
            "categories": categories
        }
    # Add default final jeopardy
    boards["final"] = {
        "category": "",
        "question": "",
        "answer": ""
    }
    return boards


def load_boards():
    if not os.path.exists(DATA_FILE):
        data = default_boards()
        save_boards(data)
        return data
    with open(DATA_FILE) as f:
        return json.load(f)


def save_boards(data):
    os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)


def _pick_daily_doubles(board: dict, count: int = 2) -> set:
    """Randomly select `count` question IDs from a board for Daily Double."""
    all_ids = [
        q["id"]
        for cat in board.get("categories", [])
        for q in cat.get("questions", [])
        if q.get("dd_eligible", True)
    ]
    return set(random.sample(all_ids, min(count, len(all_ids))))


# ── Session helpers ──────────────────────────────────────────────────────────

def _gen_code() -> str:
    while True:
        code = ''.join(random.choices(string.ascii_uppercase, k=6))
        if code not in sessions:
            return code


def _find_question(board: dict, qid: str) -> dict:
    for cat in board.get("categories", []):
        for q in cat.get("questions", []):
            if q["id"] == qid:
                return q
    raise ValueError(f"Question {qid} not found")


def _session_players_list(sess: dict) -> list:
    return [
        {"name": p["name"], "score": p["score"], "active": p["active"]}
        for p in sess["players"].values()
    ]


def _scores_list(sess: dict) -> list:
    return sorted(
        [{"name": p["name"], "score": p["score"]} for p in sess["players"].values()],
        key=lambda x: x["score"],
        reverse=True
    )


def _adjust_score(sess: dict, name: str, delta: int):
    for p in sess["players"].values():
        if p["name"] == name:
            p["score"] += delta
            return


def _is_valid_youtube_url(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return False
    if parsed.scheme != "https":
        return False
    host = parsed.netloc.lower().replace("www.", "")
    if host == "youtu.be":
        return bool(parsed.path.strip("/"))
    if host in {"youtube.com", "m.youtube.com"}:
        if parsed.path == "/watch":
            return bool(parse_qs(parsed.query).get("v", [""])[0])
        if parsed.path.startswith("/shorts/"):
            return len([p for p in parsed.path.split("/") if p]) >= 2
        if parsed.path.startswith("/embed/"):
            return len([p for p in parsed.path.split("/") if p]) >= 2
    return False


def _sanitize_board_audio_links(board: dict):
    for cat in board.get("categories", []):
        for q in cat.get("questions", []):
            raw = (q.get("audio_link") or "").strip()
            if not raw:
                q["audio_link"] = ""
            elif _is_valid_youtube_url(raw):
                q["audio_link"] = raw
            else:
                q["audio_link"] = ""


# ── HTTP Routes ──────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/host")
def host_setup():
    return render_template("host_setup.html")


@app.route("/host/<code>")
def host_game(code):
    if code not in sessions:
        abort(404)
    sess = sessions[code]
    board = sess["board"]
    round_num = sess.get("round", 1)
    return render_template("host_game.html", code=code, board=board, round_num=round_num)


@app.route("/join")
def join():
    code = request.args.get("code", "")
    return render_template("join.html", code=code)


@app.route("/player/<code>")
def player(code):
    if code not in sessions:
        abort(404)
    return render_template("player.html", code=code)


@app.route("/admin/<board_id>")
def admin(board_id):
    boards = load_boards()
    if board_id not in boards:
        abort(404)
    return redirect(url_for("edit_boards"))


@app.route("/admin/<board_id>/save", methods=["POST"])
def admin_save(board_id):
    boards = load_boards()
    if board_id not in boards:
        abort(404)
    payload = request.get_json(force=True)
    if not payload:
        return jsonify({"status": "error", "message": "No JSON payload"}), 400
    # Only sanitize audio links for board1/board2, not final
    if isinstance(payload, dict) and board_id in ['board1', 'board2']:
        _sanitize_board_audio_links(payload)
    boards[board_id] = payload
    save_boards(boards)
    return jsonify({"status": "ok"})


@app.route("/final")
def final_edit():
    return render_template("final_edit.html")


@app.route("/edit")
def edit_boards():
    boards = load_boards()
    return render_template("edit.html", boards=boards)


@app.route("/export/images", methods=["POST"])
def export_images():
    """Export all uploaded images used in boards as a zip file.
    Accepts boards data via POST to avoid modifying server's boards.json."""
    try:
        boards_data = request.get_json(force=True)
    except Exception:
        boards_data = None
    
    if not boards_data:
        return jsonify({"error": "No boards data provided"}), 400
    
    image_urls = set()
    
    # DEBUG: Log what we're searching through
    app.logger.info(f"Searching for images in boards: {list(boards_data.keys())}")
    
    # Extract images from board1 and board2
    for board_key in ['board1', 'board2']:
        if board_key in boards_data:
            board = boards_data[board_key]
            for cat in board.get('categories', []):
                for q in cat.get('questions', []):
                    # Check question and answer fields
                    for field in ['question', 'answer']:
                        text = q.get(field, '')
                        if text.startswith('[img]'):
                            # Extract URL, handling optional caption
                            url = text[5:]  # Remove [img] prefix
                            cap_idx = url.find('[cap]')
                            if cap_idx != -1:
                                url = url[:cap_idx]
                            image_urls.add(url.strip())
                            app.logger.info(f"Found image in {board_key}: {url.strip()}")
    
    # Extract images from final jeopardy
    if 'final' in boards_data:
        final = boards_data['final']
        for field in ['question', 'answer']:
            text = final.get(field, '')
            if text.startswith('[img]'):
                url = text[5:]
                cap_idx = url.find('[cap]')
                if cap_idx != -1:
                    url = url[:cap_idx]
                image_urls.add(url.strip())
                app.logger.info(f"Found image in final: {url.strip()}")
    
    app.logger.info(f"Total unique image URLs found: {len(image_urls)}")
    
    # Filter for local uploaded images only (in /uploads/ directory)
    local_images = []
    for url in image_urls:
        # Parse the URL to get just the path
        if url.startswith('/uploads/'):
            filename = url.split('/uploads/')[-1]
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            if os.path.exists(filepath):
                local_images.append((filename, filepath))
                app.logger.info(f"Found local image file: {filename}")
    
    if not local_images:
        # Check if there are ANY uploaded files to provide better error message
        uploaded_files = [f for f in os.listdir(app.config['UPLOAD_FOLDER']) 
                         if os.path.isfile(os.path.join(app.config['UPLOAD_FOLDER'], f))]
        app.logger.warning(f"No images found. Uploaded files in folder: {len(uploaded_files)}")
        if uploaded_files:
            return jsonify({
                "error": "No images found in boards. Make sure your questions/answers contain [img]/uploads/... references.",
                "debug": {
                    "uploaded_files_count": len(uploaded_files),
                    "image_urls_found": list(image_urls)
                }
            }), 404
        else:
            return jsonify({"error": "No uploaded images found"}), 404
    
    # Create zip file in memory
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        for filename, filepath in local_images:
            zip_file.write(filepath, filename)
    
    zip_buffer.seek(0)
    return send_file(
        zip_buffer,
        mimetype='application/zip',
        as_attachment=True,
        download_name='jeopardy-images.zip'
    )


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename, max_age=31536000)


@app.route("/upload/image", methods=["POST"])
def upload_image():
    if 'file' not in request.files:
        return jsonify({"error": "No file provided"}), 400
    f = request.files['file']
    if not f.filename:
        return jsonify({"error": "Empty filename"}), 400
    ext = f.filename.rsplit('.', 1)[-1].lower() if '.' in f.filename else ''
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return jsonify({"error": f"File type .{ext} not allowed"}), 400
    data = f.read()
    content_hash = hashlib.sha256(data).hexdigest()[:32]
    filename = f"{content_hash}.{ext}"
    dest = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    if not os.path.exists(dest):
        with open(dest, 'wb') as out:
            out.write(data)
    return jsonify({"url": f"/uploads/{filename}"})


@app.route("/game/<board_id>")
def game(board_id):
    boards = load_boards()
    if board_id not in boards:
        abort(404)
    return render_template("game.html", board=boards[board_id], board_id=board_id)


@app.route("/game/final")
def game_final():
    boards = load_boards()
    final = boards.get("final", {"category": "", "question": "", "answer": ""})
    return render_template("game_final.html", final=final)


@app.route("/api/board/<board_id>")
def api_board(board_id):
    boards = load_boards()
    if board_id not in boards:
        abort(404)
    return jsonify(boards[board_id])


# ── RTT background pinger ─────────────────────────────────────────────────────

_pinger_started = False

def _rtt_pinger():
    """Send ping_check to all active players every 5 seconds."""
    while True:
        socketio.sleep(5)
        for sess in list(sessions.values()):
            for sid, player in list(sess["players"].items()):
                if player["active"]:
                    socketio.emit("ping_check", {"t": time.time()}, to=sid)

@socketio.on("connect")
def on_connect():
    global _pinger_started
    if not _pinger_started:
        _pinger_started = True
        socketio.start_background_task(_rtt_pinger)


# ── SocketIO: Session lifecycle ───────────────────────────────────────────────

@socketio.on("host_create_session")
def on_host_create_session(data):
    code = _gen_code()
    sid = request.sid
    # Accept either boards={board1:...,board2:...} or legacy board=...
    if "boards" in data:
        boards_data = data["boards"]
        board1 = boards_data.get("board1") or next(iter(boards_data.values()))
        board2 = boards_data.get("board2") or board1
    else:
        board1 = data["board"]
        board2 = board1
    sessions[code] = {
        "board": board1,
        "boards": {"board1": board1, "board2": board2},
        "board_id": "board1",
        "round": 1,
        "players": {},
        "host_sid": sid,
        "used_tiles": set(),
        "buzz_queue": [],
        "active_tile": None,
        "phase": "lobby",
        "last_correct_sid": None,
        "daily_doubles": set(),
        "dd_state": None,
        "final_setup": data.get("final_setup", {"category": "Final Jeopardy", "question": "", "answer": ""}),
        "final": {
            "category": "",
            "question": "",
            "wagers": {},
            "answers": {},
            "revealed": []
        }
    }
    join_room(code)
    join_url = request.host_url.rstrip("/") + f"/join?code={code}"
    emit("session_created", {"code": code, "join_url": join_url})


@socketio.on("host_join_room")
def on_host_join_room(data):
    code = data.get("code", "")
    if code not in sessions:
        emit("error", {"message": "Session not found"})
        return
    sess = sessions[code]
    sess["host_sid"] = request.sid
    join_room(code)
    emit("player_joined", {"players": _session_players_list(sess)})
    emit("scores_updated", {"scores": _scores_list(sess)})
    emit("restore_used", {"used_tiles": list(sess["used_tiles"])})
    emit("final_setup", sess.get("final_setup", {"category": "Final Jeopardy", "question": "", "answer": ""}))
    if sess.get("daily_doubles"):
        emit("dd_tiles_set", {"question_ids": list(sess["daily_doubles"])})
    # Restore full game state so a host page reload can recover
    final = sess.get("final", {})
    emit("restore_state", {
        "phase": sess.get("phase", "lobby"),
        "final": {
            "category": final.get("category", ""),
            "question": final.get("question", ""),
            "wagers": list(final.get("wagers", {}).keys()),
            "answers": list(final.get("answers", {}).keys()),
            "revealed": final.get("revealed", []),
            "answer_map": final.get("answers", {}),
            "wager_map": final.get("wagers", {}),
        }
    })


@socketio.on("player_join")
def on_player_join(data):
    code = data.get("code", "")
    name = data.get("name", "").strip()

    if code not in sessions:
        emit("error", {"message": "Invalid session code"})
        return
    sess = sessions[code]

    if not name:
        emit("error", {"message": "Name is required"})
        return

    # Check for reconnect (existing name)
    existing_sid = next(
        (s for s, p in sess["players"].items() if p["name"] == name), None
    )
    if existing_sid:
        player_data = sess["players"].pop(existing_sid)
        player_data["active"] = True
        player_data.setdefault("half_rtt", 0.0)
        sess["players"][request.sid] = player_data
        join_room(code)
        emit("join_confirmed", {"name": name, "code": code})
        emit("ping_check", {"t": time.time()})
        socketio.emit("player_joined", {"players": _session_players_list(sess)}, room=code)
        emit("scores_updated", {"scores": _scores_list(sess)})
        if sess["phase"] == "game":
            emit("game_started", {})
            # Resync active question if there is one
            active_qid = sess.get("active_tile")
            if active_qid and active_qid not in sess["used_tiles"]:
                q_data = _find_question(sess["board"], active_qid)
                dd_state = sess.get("dd_state")
                # Check if it's a daily double that hasn't had wager set yet
                if active_qid in sess.get("daily_doubles", set()) and not dd_state:
                    # DD revealed but wager not yet set
                    last_sid = sess.get("last_correct_sid")
                    eligible_name = None
                    if last_sid and last_sid in sess["players"]:
                        eligible_name = sess["players"][last_sid]["name"]
                    player_names = [p["name"] for p in sess["players"].values() if p["active"]]
                    max_cap = 2000 if sess.get("round", 1) == 2 else 1000
                    emit("daily_double_revealed", {
                        "question_id": active_qid,
                        "points": q_data["points"],
                        "eligible_player": eligible_name,
                        "player_names": player_names,
                        "max_cap": max_cap
                    })
                elif dd_state:
                    # DD with wager set - question is visible
                    emit("daily_double_wager_set", {
                        "player_name": dd_state["player_name"],
                        "wager": dd_state["wager"]
                    })
                    emit("tile_revealed", {
                        "question_id": active_qid,
                        "question": q_data["question"],
                        "points": q_data["points"],
                        "audio_link": q_data.get("audio_link", ""),
                        "is_daily_double": True,
                        "dd_player": dd_state["player_name"],
                        "dd_wager": dd_state["wager"]
                    })
                else:
                    # Regular question
                    emit("tile_revealed", {
                        "question_id": active_qid,
                        "question": q_data["question"],
                        "points": q_data["points"],
                        "audio_link": q_data.get("audio_link", "")
                    })
                # Resync buzz queue if they're in it
                if sess.get("buzz_queue"):
                    emit("buzz_update", {"queue": sess["buzz_queue"]})
        elif sess["phase"] == "final_jeopardy":
            emit("game_started", {})
            emit("final_jeopardy_started", {"category": sess["final"]["category"]})
            if sess["final"]["question"]:
                emit("final_question_revealed", {"question": sess["final"]["question"]})
        return

    if sess["phase"] != "lobby":
        emit("error", {"message": "Game already in progress"})
        return

    sess["players"][request.sid] = {"name": name, "score": 0, "active": True, "half_rtt": 0.0}
    join_room(code)
    emit("join_confirmed", {"name": name, "code": code})
    emit("ping_check", {"t": time.time()})
    socketio.emit("player_joined", {"players": _session_players_list(sess)}, room=code)



@socketio.on("pong_check")
def on_pong_check(data):
    sent_at = data.get("t")
    if sent_at is None:
        return
    rtt = time.time() - sent_at
    sid = request.sid
    for sess in sessions.values():
        if sid in sess["players"]:
            sess["players"][sid]["half_rtt"] = rtt / 2.0
            break


@socketio.on("disconnect")
def on_disconnect():
    sid = request.sid
    for code, sess in sessions.items():
        if sid in sess["players"]:
            sess["players"][sid]["active"] = False
            socketio.emit(
                "player_joined", {"players": _session_players_list(sess)}, room=code
            )
            break


@socketio.on("player_request_sync")
def on_player_request_sync(data):
    """Handle player request to resync game state (for zombie connections)."""
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    sid = request.sid
    
    # Verify this player is in the session
    if sid not in sess["players"]:
        return
    
    # Re-join room in case they fell out
    join_room(code)
    
    # Send current scores
    emit("scores_updated", {"scores": _scores_list(sess)})
    
    # If game is active, resync game state
    if sess["phase"] == "game":
        emit("game_started", {})
        
        # Resync active question if there is one
        active_qid = sess.get("active_tile")
        if active_qid and active_qid not in sess["used_tiles"]:
            q_data = _find_question(sess["board"], active_qid)
            dd_state = sess.get("dd_state")
            
            # Check if it's a daily double that hasn't had wager set yet
            if active_qid in sess.get("daily_doubles", set()) and not dd_state:
                # DD revealed but wager not yet set
                last_sid = sess.get("last_correct_sid")
                eligible_name = None
                if last_sid and last_sid in sess["players"]:
                    eligible_name = sess["players"][last_sid]["name"]
                player_names = [p["name"] for p in sess["players"].values() if p["active"]]
                max_cap = 2000 if sess.get("round", 1) == 2 else 1000
                emit("daily_double_revealed", {
                    "question_id": active_qid,
                    "points": q_data["points"],
                    "eligible_player": eligible_name,
                    "player_names": player_names,
                    "max_cap": max_cap
                })
            elif dd_state:
                # DD with wager set - question is visible
                emit("daily_double_wager_set", {
                    "player_name": dd_state["player_name"],
                    "wager": dd_state["wager"]
                })
                emit("tile_revealed", {
                    "question_id": active_qid,
                    "question": q_data["question"],
                    "points": q_data["points"],
                    "audio_link": q_data.get("audio_link", ""),
                    "is_daily_double": True,
                    "dd_player": dd_state["player_name"],
                    "dd_wager": dd_state["wager"]
                })
            else:
                # Regular question
                emit("tile_revealed", {
                    "question_id": active_qid,
                    "question": q_data["question"],
                    "points": q_data["points"],
                    "audio_link": q_data.get("audio_link", ""),
                    "timer_duration": q_data.get("timer_duration")
                })
            
            # Resync buzz queue if they're in it
            if sess.get("buzz_queue"):
                emit("buzz_update", {"queue": sess["buzz_queue"]})
    
    elif sess["phase"] == "final_jeopardy":
        emit("game_started", {})
        emit("final_jeopardy_started", {"category": sess["final"]["category"]})
        if sess["final"]["question"]:
            emit("final_question_revealed", {"question": sess["final"]["question"]})


# ── SocketIO: Game flow ───────────────────────────────────────────────────────

@socketio.on("host_start_game")
def on_host_start_game(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    sess["phase"] = "game"
    sess["daily_doubles"] = _pick_daily_doubles(sess["board"], 1)
    socketio.emit("game_started", {}, room=code)
    socketio.emit("dd_tiles_set", {"question_ids": list(sess["daily_doubles"])}, room=code)


@socketio.on("host_reveal_tile")
def on_host_reveal_tile(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    qid = data["question_id"]
    sess["active_tile"] = qid
    q_data = _find_question(sess["board"], qid)

    if qid in sess.get("daily_doubles", set()):
        last_sid = sess.get("last_correct_sid")
        eligible_name = None
        if last_sid and last_sid in sess["players"]:
            eligible_name = sess["players"][last_sid]["name"]
        player_names = [p["name"] for p in sess["players"].values() if p["active"]]
        max_cap = 2000 if sess.get("round", 1) == 2 else 1000
        socketio.emit("daily_double_revealed", {
            "question_id": qid,
            "points": q_data["points"],
            "eligible_player": eligible_name,
            "player_names": player_names,
            "max_cap": max_cap
        }, room=code)
    else:
        socketio.emit("tile_revealed", {
            "question_id": qid,
            "question": q_data["question"],
            "points": q_data["points"],
            "audio_link": q_data.get("audio_link", ""),
            "timer_duration": q_data.get("timer_duration")  # null if not set
        }, room=code)


@socketio.on("host_reveal_answer")
def on_host_reveal_answer(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    qid = data["question_id"]
    q_data = _find_question(sess["board"], qid)
    socketio.emit("answer_revealed", {
        "question_id": qid,
        "answer": q_data["answer"]
    }, room=code)


@socketio.on("host_mark_used")
def on_host_mark_used(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    qid = data["question_id"]
    sess["used_tiles"].add(qid)
    sess["active_tile"] = None
    sess["buzz_queue"] = []
    sess["dd_state"] = None
    socketio.emit("tile_used", {"question_id": qid}, room=code)
    socketio.emit("buzz_update", {"queue": []}, room=code)
    # Check if all tiles on current board are used
    total = sum(len(cat["questions"]) for cat in sess["board"]["categories"])
    if len(sess["used_tiles"]) >= total and sess["phase"] == "game":
        socketio.emit("round_complete", {"round": sess["round"]}, room=code)


@socketio.on("host_unmark_tile")
def on_host_unmark_tile(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    qid = data["question_id"]
    sess["used_tiles"].discard(qid)
    socketio.emit("tile_restored", {"question_id": qid}, room=code)


@socketio.on("host_next_round")
def on_host_next_round(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    sess["round"] = 2
    sess["board"] = sess["boards"]["board2"]
    sess["board_id"] = "board2"
    sess["used_tiles"] = set()
    sess["active_tile"] = None
    sess["buzz_queue"] = []
    sess["dd_state"] = None
    sess["daily_doubles"] = _pick_daily_doubles(sess["board"], 2)
    socketio.emit("round_changed", {"round": 2}, room=code)
    socketio.emit("dd_tiles_set", {"question_ids": list(sess["daily_doubles"])}, room=code)


@socketio.on("host_remove_buzzer")
def on_host_remove_buzzer(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    if sess["buzz_queue"]:
        sess["buzz_queue"].pop(0)
    socketio.emit("buzz_update", {
        "queue": [e["name"] for e in sess["buzz_queue"]]
    }, room=code)


# ── SocketIO: Buzz ────────────────────────────────────────────────────────────

@socketio.on("buzz")
def on_buzz(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    sid = request.sid
    if sid not in sess["players"]:
        return
    if sess["active_tile"] is None:
        return
    already_in = any(entry["sid"] == sid for entry in sess["buzz_queue"])
    if not already_in:
        player = sess["players"][sid]
        estimated_click_time = time.time() - player.get("half_rtt", 0.0)
        entry = {"name": player["name"], "sid": sid, "t": estimated_click_time}
        sess["buzz_queue"].append(entry)
        sess["buzz_queue"].sort(key=lambda e: e["t"])
        socketio.emit("buzz_update", {
            "queue": [e["name"] for e in sess["buzz_queue"]]
        }, room=code)


@socketio.on("host_clear_buzz")
def on_host_clear_buzz(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sessions[code]["buzz_queue"] = []
    socketio.emit("buzz_update", {"queue": []}, room=code)


# ── SocketIO: Scoring ─────────────────────────────────────────────────────────

@socketio.on("host_score_correct")
def on_host_score_correct(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    player_name = data["player_name"]
    sid_match = next(
        (sid for sid, p in sess["players"].items() if p["name"] == player_name), None
    )
    if sid_match:
        sess["last_correct_sid"] = sid_match
    _adjust_score(sess, player_name, data["points"])
    socketio.emit("scores_updated", {"scores": _scores_list(sess)}, room=code)


@socketio.on("host_score_wrong")
def on_host_score_wrong(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    _adjust_score(sess, data["player_name"], -data["points"])
    socketio.emit("scores_updated", {"scores": _scores_list(sess)}, room=code)


@socketio.on("host_adjust_score")
def on_host_adjust_score(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    player_name = data.get("player_name", "")
    amount = data.get("amount", 0)
    if not player_name or amount == 0:
        return
    _adjust_score(sess, player_name, amount)
    socketio.emit("scores_updated", {"scores": _scores_list(sess)}, room=code)


# ── SocketIO: Daily Double ────────────────────────────────────────────────────

@socketio.on("host_dd_set_wager")
def on_host_dd_set_wager(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    qid = sess.get("active_tile")
    if not qid:
        return
    q_data = _find_question(sess["board"], qid)
    player_name = data.get("player_name", "")
    max_cap = 2000 if sess.get("round", 1) == 2 else 1000
    player_score = next(
        (p["score"] for p in sess["players"].values() if p["name"] == player_name), 0
    )
    max_wager = max(max_cap, player_score) if player_score > 0 else max_cap
    wager = max(5, min(int(data.get("wager", 5)), max_wager))
    sess["dd_state"] = {
        "question_id": qid,
        "player_name": player_name,
        "wager": wager,
        "points": q_data["points"]
    }
    socketio.emit("daily_double_wager_set", {
        "player_name": player_name,
        "wager": wager
    }, room=code)
    socketio.emit("tile_revealed", {
        "question_id": qid,
        "question": q_data["question"],
        "points": q_data["points"],
        "audio_link": q_data.get("audio_link", ""),
        "timer_duration": q_data.get("timer_duration"),
        "is_daily_double": True,
        "dd_player": player_name,
        "dd_wager": wager
    }, room=code)


# ── SocketIO: Final Jeopardy ──────────────────────────────────────────────────

@socketio.on("host_start_final")
def on_host_start_final(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    sess["phase"] = "final_jeopardy"
    category = data.get("category", "Final Jeopardy")
    sess["final"]["category"] = category
    socketio.emit("final_jeopardy_started", {"category": category}, room=code)


@socketio.on("host_reveal_final_question")
def on_host_reveal_final_question(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    question = data.get("question", "")
    sess["final"]["question"] = question
    socketio.emit("final_question_revealed", {"question": question}, room=code)


@socketio.on("submit_wager")
def on_submit_wager(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    sid = request.sid
    if sid not in sess["players"]:
        return
    name = sess["players"][sid]["name"]
    score = sess["players"][sid]["score"]
    max_wager = max(score, 0)
    amount = max(0, min(int(data.get("amount", 0)), max_wager))
    sess["final"]["wagers"][name] = amount
    emit("wager_locked", {"amount": amount})
    host_sid = sess["host_sid"]
    socketio.emit("wager_submitted", {"name": name}, room=host_sid)
    eligible = [
        p["name"] for p in sess["players"].values()
        if p["score"] >= 0 and p["active"]
    ]
    if all(n in sess["final"]["wagers"] for n in eligible):
        socketio.emit("all_wagers_in", {}, room=host_sid)


@socketio.on("submit_final_answer")
def on_submit_final_answer(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    sid = request.sid
    if sid not in sess["players"]:
        return
    name = sess["players"][sid]["name"]
    sess["final"]["answers"][name] = data.get("answer", "")
    host_sid = sess["host_sid"]
    socketio.emit("final_answer_submitted", {"name": name}, room=host_sid)
    eligible = [
        p["name"] for p in sess["players"].values()
        if p["score"] >= 0 and p["active"]
    ]
    if all(n in sess["final"]["answers"] for n in eligible):
        socketio.emit("all_answers_in", {}, room=host_sid)


@socketio.on("host_reveal_final_answer")
def on_host_reveal_final_answer(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    name = data["player_name"]
    sess["final"]["revealed"].append(name)
    socketio.emit("final_answer_revealed", {
        "name": name,
        "answer": sess["final"]["answers"].get(name, ""),
        "wager": sess["final"]["wagers"].get(name, 0)
    }, room=code)


@socketio.on("host_final_correct")
def on_host_final_correct(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    name = data["player_name"]
    wager = sess["final"]["wagers"].get(name, 0)
    _adjust_score(sess, name, wager)
    socketio.emit("scores_updated", {"scores": _scores_list(sess)}, room=code)


@socketio.on("host_final_wrong")
def on_host_final_wrong(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    name = data["player_name"]
    wager = sess["final"]["wagers"].get(name, 0)
    _adjust_score(sess, name, -wager)
    socketio.emit("scores_updated", {"scores": _scores_list(sess)}, room=code)


@socketio.on("host_end_game")
def on_host_end_game(data):
    code = data.get("code", "")
    if code not in sessions:
        return
    sess = sessions[code]
    sess["phase"] = "ended"
    socketio.emit("game_ended", {"final_scores": _scores_list(sess)}, room=code)


if __name__ == "__main__":
    socketio.run(app, debug=True)
