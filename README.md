> This is 100% vibe coded so don't expect it to be perfect, well coded, or lacking security vulnerabilities. Theres a reason I haven't opened up my domain for others.

# Jeopardy

A self-hosted, real-time multiplayer Jeopardy web app built with Flask and Socket.IO.

## Features

### Game Play
- **Multiplayer**: Host a game with a 6-letter code; players join on their phones
- **Real-time**: All actions (tile reveals, buzzes, scores) sync instantly
- **Player reconnection**: Players can disconnect and rejoin seamlessly
- **Buzz queue**: Tracks buzz order so second-in-line can answer if first is wrong
- **Question timer**: Optional per-question countdown timer with visual progress bar
- **Question blurring**: Questions blur when someone buzzes to prevent reading ahead
- **Daily Double**: 1 hidden DD in round 1, 2 in round 2 — host sets wager, scores by wager amount
  - Optional DD exclusion per question in board editor
- **Scoring**: Host marks answers correct/wrong; € scoring system
  - Manual score adjustment controls always visible
- **Final Jeopardy**: Players wager secretly, type answers on phone, host reveals one by one
- **Two boards**: Board 1 (€100–€500) and Board 2 (€200–€1000), 5 categories × 5 questions each
- **Tile animation**: Clicking a tile expands it fullscreen to reveal the question, then answer
- **Solo play**: Play either board locally without multiplayer

### Board Editor
- **Rich content**: Questions and answers support images with optional captions
  - Paste images directly from clipboard or upload files
  - Click images to zoom preview
  - Drag and drop to swap cells
  - Export all used images as a ZIP file
- **YouTube audio**: Add optional YouTube links to play background music during questions
- **Daily Double control**: Mark specific questions as DD-ineligible
- **Custom timers**: Set per-question timer durations
- **Drag to reorder**: Drag categories or cells to swap positions
- **localStorage save**: Boards persist in browser; JSON export/import for backup/sharing
- **Test mode**: Preview boards in solo play before hosting

---

## Running with Docker

The image is published to GitHub Container Registry when a version tag (for example, `1.7.1`) is pushed. You only need two files — no local clone required:

```bash
# Download the compose file and example env
curl -O https://raw.githubusercontent.com/oneautumnmango/jeopardy/main/docker-compose.yml
curl -O https://raw.githubusercontent.com/oneautumnmango/jeopardy/main/.env.example

# Copy and edit the env file
cp .env.example .env
# edit .env and set SECRET_KEY

docker compose up -d
docker compose down   # to stop
```

The app will be available at `http://localhost:5000`. Docker pulls `ghcr.io/oneautumnmango/jeopardy:latest` automatically — no local build needed.

To get the latest image after a tagged release:

```bash
docker compose pull && docker compose up -d
```

**Secret key** — copy `.env.example` to `.env` and set `SECRET_KEY` to a random string:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

> **Note**: Board data is persisted via the `./data` volume mount. Uploaded images are persisted via the `./uploads` volume mount. Sessions (active games) are in-memory and are lost if the container restarts.

---

## Development

```bash
git clone <repo-url>
cd jeopardy
python -m venv .venv
source .venv/bin/activate        # Linux / macOS
# .venv\Scripts\activate.bat     # Windows
pip install -r requirements.txt
gunicorn app:app --worker-class=geventwebsocket.gunicorn.workers.GeventWebSocketWorker --workers=1 -b 0.0.0.0:5000
```

Open [http://localhost:5000](http://localhost:5000).

---

## How to Play (Multiplayer)

### Host

1. Go to **Edit Boards** to fill in your categories, questions, and answers (saved to your browser).
   - Add images by pasting from clipboard or uploading files
   - Add optional captions to images using `[img]url[cap]caption text`
   - Add YouTube links for background music during questions
   - Set per-question timers or default timer for all questions
   - Drag cells or categories to reorder
   - Mark questions as DD-ineligible if needed
   - Export images as ZIP for backup
2. Click **Host Game** → **Create Session**.
3. Share the **6-letter code** (or the join URL) with players.
4. When everyone has joined, click **Start Game**.
5. On the board:
   - Click a tile → question appears fullscreen on all screens
   - **Shift-click** a tile → toggle it used/unused without opening it
   - Question automatically blurs when someone buzzes
   - Timer counts down if set for that question
   - Click **Reveal Answer** to show the answer
   - Click **Mark Used & Close** to close the tile (it goes dark)
6. **Daily Double**: when a DD tile is clicked, a splash screen appears — click through to enter the wager, then proceed as normal
7. **Buzz Panel**: shows who buzzed first; Correct/Wrong buttons adjust score and clear the queue
8. If you get disconnected, just rejoin with the same name — your score and position will be restored.
6. **Scores Panel**: always visible with manual adjustment controls
9. **Final Jeopardy**: enter the category + question in the sidebar, click **Start Final Jeopardy**, then **Reveal Question** when all wagers are in; reveal each player's answer one by one

### Players (on phones)

1. Go to the site → **Join Game** → enter the 6-letter code and your name.
2. Wait for host to start.
3. When a question is revealed: press **BUZZ!** to buzz in.
4. Your position in the buzz queue is shown on screen.
5. For Final Jeopardy: enter your wager, then your answer when the question appears.

### Solo Play

Visit `/game/board1` or `/game/board2` directly.

---

## Board Editor

- **Images**: Paste images directly from clipboard or upload. Add optional captions with `[cap]text`
- **YouTube Audio**: Paste YouTube URLs to play music during questions (buzz stops playback)
- **Timers**: Set per-question timers or a default timer for all questions
- **Daily Double Control**: Check "No DD" to exclude specific questions from DD selection
- **Drag & Drop**: Drag categories or cells to swap positions
- **Preview**: Click images to zoom, test boards in solo mode before hosting
- **Storage**: Boards saved in **browser localStorage** — persist across refreshes on same device
- **Export/Import**: Download boards as JSON files for backup or sharing
- **Export Images**: Download all uploaded images used in your boards as a ZIP file

> **Note**: Board data lives in your browser. Clearing browser data will reset boards to defaults.

---

## Running Tests

```bash
pytest tests/ -v
```

---

## Project Structure

```
jeopardy/
├── app.py                    # Flask app: HTTP routes + all SocketIO handlers
├── Dockerfile
├── docker-compose.yml
├── ├── favicon.svg           # Jeopardy-themed favicon
│   └── js/
│       ├── edit.js           # Board editor: image upload, drag/drop, timers
│       ├── game.js           # Solo game: fullscreen overlay + used-tile state
│       ├── host.js           # Host setup page: create session, lobby
│       ├── host_game.js      # Host game: board control, buzz, scoring, final, timers
│       └── player.js         # Player phone view: buzz, scores, final, reconnect
│       ├── admin.js          # Admin: localStorage save + export/import
│       ├── game.js           # Solo game: fullscreen overlay + used-tile state
│       edit.html             # Board editor (board1, board2, final)
│   ├── final_edit.html       # Final Jeopardy editor (legacy)
│   ├── game.html             # Solo game board
│   ├── game_final.html       # Solo final jeopardy
│   ├── host_setup.html       # Host setup + lobby
│   ├── host_game.html        # Host game view
│   ├── join.html             # Player join page
│   └── player.html           # Player phone view
├── tests/
│   ├── test_routes.py        # HTTP route tests
│   ├── test_routes_extra.py  # Additional route tests (uploads, exports)
│   ├── test_data.py          # Board data + helper function tests
│   ├── test_socketio.py      # SocketIO event handler tests
│   ├── test_socketio_extra.py# Additional SocketIO tests (scoring, adjust, DD)
│   └── test_player_reconnect.py # Player reconnection scenario
│   ├── join.html             # Player join page
│   └── player.html           # Player phone view
├── tests/
│   ├── test_routes.py        # HTTP route tests
│   ├── test_data.py          # Board data model tests
│   └── test_socketio.py      # SocketIO event handler tests
├── requirements.txt
├── .gitignore
└── README.md
```
