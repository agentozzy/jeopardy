// game.js — fullscreen overlay state machine + localStorage for used cells

const STORAGE_KEY = `jeopardy-used-${BOARD_ID}`;

function getUsedIds() {
  try {
    return new Set(JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]'));
  } catch {
    return new Set();
  }
}

function markUsed(id) {
  const used = getUsedIds();
  used.add(id);
  localStorage.setItem(STORAGE_KEY, JSON.stringify([...used]));
}

function applyUsedState() {
  const used = getUsedIds();
  used.forEach(id => {
    const cell = document.getElementById(id);
    if (cell) setCellUsed(cell);
  });
}

function setCellUsed(cell) {
  cell.className = 'cell question-cell used';
  const pd = cell.querySelector('.points-display');
  if (pd) pd.classList.add('hidden');
}

function resetBoard() {
  localStorage.removeItem(STORAGE_KEY);
  window.location.reload();
}

// ── Question content renderer ─────────────────────────────────────────────────

function spaceUnderscores(text) {
  // Separate consecutive underscores with a narrow no-break space so they're countable
  return text.replace(/_+/g, m => Array.from(m).join('\u202F'));
}

function renderQuestionContent(text, el) {
  if (text && text.startsWith('[img]')) {
    el.textContent = '';
    const raw = text.slice(5); // strip [img]
    const capIdx = raw.indexOf('[cap]');
    const src = capIdx === -1 ? raw : raw.slice(0, capIdx);
    const caption = capIdx === -1 ? '' : raw.slice(capIdx + 5).trim();
    const img = document.createElement('img');
    img.src = src;
    img.className = 'overlay-question-img';
    el.appendChild(img);
    if (caption) {
      const cap = document.createElement('div');
      cap.className = 'overlay-img-caption';
      cap.textContent = spaceUnderscores(caption);
      el.appendChild(cap);
    }
  } else {
    el.textContent = spaceUnderscores(text || '');
  }
}

// ── Fullscreen overlay ─────────────────────────────────────────────────────────

let overlayState = 'idle';
let overlayCell = null;
let overlayYoutubeId = '';
let overlayMusicPlaying = false;
let overlayYouTubePlayer = null;
let overlayYouTubePlayerToken = 0;
let overlayYouTubeReady = false;
let overlayYouTubePendingPlay = false;

function openOverlay(cell) {
  const overlay = document.getElementById('tile-overlay');
  document.getElementById('overlay-points').textContent = `€${cell.dataset.points}`;
  const textEl = document.getElementById('overlay-text');
  renderQuestionContent(cell.dataset.question, textEl);
  stopOverlayMusic();
  const source = musicSource(cell.dataset.audioLink || '');
  overlayYoutubeId = source.youtubeId;
  resetOverlayYouTubePlayerIfDifferentVideo();
  const playBtn = document.getElementById('overlay-play-music-btn');
  if (playBtn) {
    playBtn.textContent = '▶ Play Music';
    playBtn.classList.toggle('hidden', !overlayYoutubeId);
  }
  prepareOverlayYouTubePlayer();
  textEl.className = 'overlay-text question-text';
  document.getElementById('overlay-hint').textContent = 'Click anywhere to reveal answer';

  overlay.classList.remove('hidden');
  // Force reflow before adding active class so transition fires
  overlay.offsetHeight;
  overlay.classList.add('active');

  overlayState = 'showing-question';
  overlayCell = cell;
}

function handleOverlayClick() {
  if (overlayState === 'showing-question') {
    stopOverlayMusic();
    const playBtn = document.getElementById('overlay-play-music-btn');
    if (playBtn) playBtn.classList.add('hidden');
    renderQuestionContent(overlayCell.dataset.answer, document.getElementById('overlay-text'));
    document.getElementById('overlay-text').className = 'overlay-text answer-text';
    document.getElementById('overlay-hint').textContent = 'Click anywhere to close';
    overlayState = 'showing-answer';
  } else if (overlayState === 'showing-answer') {
    closeOverlay();
    setCellUsed(overlayCell);
    markUsed(overlayCell.dataset.id);
    overlayCell = null;
  }
}

function closeOverlay() {
  stopOverlayMusic();
  const overlay = document.getElementById('tile-overlay');
  overlay.classList.remove('active');
  overlay.addEventListener('transitionend', () => {
    overlay.classList.add('hidden');
    overlayState = 'idle';
  }, { once: true });
}

// ── Init ──────────────────────────────────────────────────────────────────────

document.addEventListener('DOMContentLoaded', () => {
  // Inject overlay into body
  const overlayEl = document.createElement('div');
  overlayEl.id = 'tile-overlay';
  overlayEl.className = 'tile-overlay hidden';
  overlayEl.innerHTML = `
    <div class="tile-overlay-content">
      <div id="overlay-points" class="overlay-points"></div>
      <div id="overlay-text" class="overlay-text"></div>
      <div class="overlay-actions" style="margin-top:0.8rem">
        <button id="overlay-play-music-btn" class="btn btn-secondary hidden">▶ Play Music</button>
      </div>
      <div id="overlay-hint" class="overlay-hint"></div>
      <div id="overlay-music-player-wrap" style="position:absolute;width:1px;height:1px;overflow:hidden;opacity:0;pointer-events:none" aria-hidden="true">
        <div id="overlay-music-player"></div>
      </div>
    </div>
  `;
  document.body.appendChild(overlayEl);
  overlayEl.addEventListener('click', handleOverlayClick);
  const musicBtn = document.getElementById('overlay-play-music-btn');
  if (musicBtn) {
    musicBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      toggleOverlayMusic();
    });
  }

  applyUsedState();

  document.querySelectorAll('.question-cell').forEach(cell => {
    cell.addEventListener('click', () => {
      if (!cell.classList.contains('used')) openOverlay(cell);
    });
  });
});

function toggleOverlayMusic() {
  if (!overlayYoutubeId) return;
  const btn = document.getElementById('overlay-play-music-btn');
  if (!btn) return;

  if (!overlayYouTubePlayer || !overlayYouTubeReady) {
    overlayYouTubePendingPlay = true;
    if (btn) btn.textContent = 'Loading…';
    toggleYouTube(btn);
    return;
  }

  toggleYouTube(btn);
}

function stopOverlayMusic() {
  const btn = document.getElementById('overlay-play-music-btn');
  if (overlayYouTubePlayer && typeof overlayYouTubePlayer.pauseVideo === 'function') {
    overlayYouTubePlayer.pauseVideo();
  }
  overlayMusicPlaying = false;
  if (btn) btn.textContent = '▶ Play Music';
}

async function toggleYouTube(btn) {
  btn.disabled = true;
  try {
    await ensureYouTubeApi();
    ensureOverlayPlayerMount();
    if (!overlayYouTubePlayer) {
      overlayYouTubePendingPlay = true;
      createOverlayYouTubePlayer(btn);
      return;
    }

    let currentId = '';
    try {
      const currentData = overlayYouTubePlayer.getVideoData ? overlayYouTubePlayer.getVideoData() : null;
      currentId = currentData ? currentData.video_id : '';
    } catch {
      destroyOverlayYouTubePlayer();
      createOverlayYouTubePlayer(btn);
      return;
    }
    if (currentId !== overlayYoutubeId) {
      destroyOverlayYouTubePlayer();
      overlayYouTubePendingPlay = true;
      createOverlayYouTubePlayer(btn);
      return;
    }

    if (overlayMusicPlaying) {
      overlayYouTubePlayer.pauseVideo();
      overlayMusicPlaying = false;
      btn.textContent = '▶ Play Music';
    } else {
      overlayYouTubePlayer.playVideo();
      overlayMusicPlaying = true;
      btn.textContent = '■ Stop Music';
    }
  } catch {
    btn.textContent = 'Playback unavailable';
    setTimeout(() => {
      if (!overlayMusicPlaying) btn.textContent = '▶ Play Music';
    }, 1200);
  } finally {
    btn.disabled = false;
  }
}

function createOverlayYouTubePlayer(btn) {
  const token = ++overlayYouTubePlayerToken;
  overlayYouTubeReady = false;
  overlayYouTubePlayer = new YT.Player('overlay-music-player', {
    videoId: overlayYoutubeId,
    playerVars: {
      autoplay: 1,
      controls: 0,
      disablekb: 1,
      playsinline: 1,
      rel: 0
    },
    events: {
      onReady: (event) => {
        if (token !== overlayYouTubePlayerToken) return;
        overlayYouTubeReady = true;
        if (overlayYouTubePendingPlay) {
          overlayYouTubePendingPlay = false;
          event.target.playVideo();
        }
      },
      onStateChange: (event) => {
        if (token !== overlayYouTubePlayerToken) return;
        overlayMusicPlaying = event.data === YT.PlayerState.PLAYING;
        if (overlayMusicPlaying) overlayYouTubePendingPlay = false;
        const playBtn = document.getElementById('overlay-play-music-btn');
        if (playBtn) {
          playBtn.textContent = overlayMusicPlaying ? '■ Stop Music' : '▶ Play Music';
        }
      },
      onError: () => {
        if (token !== overlayYouTubePlayerToken) return;
        overlayMusicPlaying = false;
        overlayYouTubeReady = false;
        overlayYouTubePendingPlay = false;
        const playBtn = document.getElementById('overlay-play-music-btn');
        if (playBtn) playBtn.textContent = 'Playback unavailable';
        destroyOverlayYouTubePlayer();
      }
    }
  });
  overlayMusicPlaying = false;
  if (btn) btn.textContent = 'Loading…';
}

function destroyOverlayYouTubePlayer() {
  overlayYouTubePlayerToken += 1;
  overlayYouTubePlayer = null;
  overlayMusicPlaying = false;
  overlayYouTubeReady = false;
  overlayYouTubePendingPlay = false;
  const wrap = document.getElementById('overlay-music-player-wrap');
  if (wrap) {
    wrap.innerHTML = '<div id="overlay-music-player"></div>';
  }
}

function ensureOverlayPlayerMount() {
  if (document.getElementById('overlay-music-player')) return;
  const wrap = document.getElementById('overlay-music-player-wrap');
  if (!wrap) return;
  const div = document.createElement('div');
  div.id = 'overlay-music-player';
  wrap.appendChild(div);
}

function resetOverlayYouTubePlayerIfDifferentVideo() {
  if (!overlayYouTubePlayer) return;
  const currentData = overlayYouTubePlayer.getVideoData ? overlayYouTubePlayer.getVideoData() : null;
  const currentId = currentData ? currentData.video_id : '';
  if (currentId !== overlayYoutubeId) {
    destroyOverlayYouTubePlayer();
    overlayMusicPlaying = false;
  }
}

async function prepareOverlayYouTubePlayer() {
  if (!overlayYoutubeId) return;
  try {
    await ensureYouTubeApi();
    ensureOverlayPlayerMount();
    if (!overlayYouTubePlayer) {
      createOverlayYouTubePlayer();
      return;
    }
    const currentData = overlayYouTubePlayer.getVideoData ? overlayYouTubePlayer.getVideoData() : null;
    const currentId = currentData ? currentData.video_id : '';
    if (currentId !== overlayYoutubeId) {
      destroyOverlayYouTubePlayer();
      createOverlayYouTubePlayer();
    }
  } catch {
    destroyOverlayYouTubePlayer();
  }
}

function musicSource(rawUrl) {
  if (!rawUrl) return { youtubeId: '' };
  let url;
  try {
    url = new URL(rawUrl);
  } catch {
    return { youtubeId: '' };
  }

  const host = url.hostname.toLowerCase().replace(/^www\./, '');

  if (host === 'youtu.be') {
    const id = url.pathname.split('/').filter(Boolean)[0];
    return { youtubeId: id || '' };
  }

  if (host === 'youtube.com' || host === 'm.youtube.com') {
    if (url.pathname === '/watch') {
      const id = url.searchParams.get('v');
      return { youtubeId: id || '' };
    }
    if (url.pathname.startsWith('/shorts/')) {
      const id = url.pathname.split('/')[2];
      return { youtubeId: id || '' };
    }
    if (url.pathname.startsWith('/embed/')) {
      const id = url.pathname.split('/')[2];
      return { youtubeId: id || '' };
    }
  }

  return { youtubeId: '' };
}

let ytApiPromise = null;
function ensureYouTubeApi() {
  if (window.YT && window.YT.Player) return Promise.resolve();
  if (ytApiPromise) return ytApiPromise;
  ytApiPromise = new Promise((resolve) => {
    const prev = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => {
      if (typeof prev === 'function') prev();
      resolve();
    };
    if (!document.querySelector('script[src="https://www.youtube.com/iframe_api"]')) {
      const script = document.createElement('script');
      script.src = 'https://www.youtube.com/iframe_api';
      document.head.appendChild(script);
    }
  });
  return ytApiPromise;
}
