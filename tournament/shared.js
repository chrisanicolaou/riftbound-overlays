// Tournament overlay: logic shared by overlay.html and control.html. No DOM access at the top level, so
// tests/tournament.test.js can run this file in a sandbox and call its functions directly.
//
// The control panel (an OBS dock) owns the match state and broadcasts it through OBS's built-in WebSocket server
// (obs-websocket v5, BroadcastCustomEvent). The overlay listens for those broadcasts and draws them. Messages are
// the eventData of a CustomEvent, always tagged { rb: 'tournament' }:
//   { type: 'state', state }          the full match state (control → everyone)
//   { type: 'spotlight', spotlight }  a card that was just played, { image, name }, from the card detector. The
//                                     overlay fades it in over the bottom right, holds it, then fades it out.
//   { type: 'hello' }                 "send me the state" (overlay or detector → control, on connect)
//   { type: 'detector', detector }    the card detector's status, every 10 s (detector → control panel)
//   { type: 'flag', flag }            "the detector got something wrong here", { note } (control panel → detector)

const RB_TAG = 'tournament';
const POINTS_TO_WIN = 8;
const DEFAULT_TIMER_MINUTES = 50;
const CARD_HOLD_MS = 5000; // how long a played card stays up before fading out

function defaultState() {
  return {
    players: [
      { name: 'Player 1', legend: "Kai'Sa", title: 'Daughter of the Void', points: 0 },
      { name: 'Player 2', legend: 'Kennen', title: 'Heart of the Tempest', points: 0 }
    ],
    games: [0, 0, 0], // per game: 0 not played, 1 left player won, 2 right player won
    event: { store: '', set: '', name: '' },
    round: 'Round 1',
    chat: false, // the bottom-right chat box (Prochat sits under the overlay there)
    timer: { minutes: DEFAULT_TIMER_MINUTES, running: false, endsAt: 0, remainingMs: DEFAULT_TIMER_MINUTES * 60000 }
  };
}

function clampInt(v, lo, hi, fallback) {
  const n = Math.round(Number(v));
  return Number.isFinite(n) ? Math.max(lo, Math.min(hi, n)) : fallback;
}

function str(v, fallback, max) {
  return typeof v === 'string' ? v.slice(0, max || 80) : fallback;
}

// Fills gaps and clamps values, so a state from an older version, a hand-edited one or a bad message can't break
// the overlay.
function normaliseState(input) {
  const d = defaultState();
  const s = input && typeof input === 'object' ? input : {};
  const players = Array.isArray(s.players) ? s.players : [];
  const out = {
    players: d.players.map((dp, i) => {
      const p = players[i] && typeof players[i] === 'object' ? players[i] : {};
      return {
        name: str(p.name, dp.name, 40),
        legend: str(p.legend, dp.legend, 40),
        title: str(p.title, dp.title, 60),
        points: clampInt(p.points, 0, POINTS_TO_WIN, 0)
      };
    }),
    games: d.games.map((_, i) => (Array.isArray(s.games) && [0, 1, 2].includes(s.games[i]) ? s.games[i] : 0)),
    event: {
      store: str(s.event && s.event.store, '', 60),
      set: str(s.event && s.event.set, '', 60),
      name: str(s.event && s.event.name, '', 80)
    },
    round: str(s.round, d.round, 40),
    // Older saved states had bottomRight: 'card' | 'chat' | 'empty' instead.
    chat: typeof s.chat === 'boolean' ? s.chat : s.bottomRight === 'chat',
    timer: { ...d.timer }
  };
  const t = s.timer && typeof s.timer === 'object' ? s.timer : {};
  out.timer.minutes = clampInt(t.minutes, 1, 180, DEFAULT_TIMER_MINUTES);
  out.timer.running = t.running === true && Number.isFinite(t.endsAt) && t.endsAt > 0;
  out.timer.endsAt = out.timer.running ? t.endsAt : 0;
  out.timer.remainingMs = Number.isFinite(t.remainingMs) ? t.remainingMs : out.timer.minutes * 60000;
  return out;
}

// ---- Score track ---------------------------------------------------------------------------------------------

// Seven skewed segments per player, growing towards the "8" diamond in the middle. The left player's run left to
// right, the right player's mirror them, so both fill towards the centre.
const SEGMENT_HEIGHTS = [10, 12, 14, 16, 18, 20, 22];

function scoreSegments(points, side) {
  if (side === 'left') return SEGMENT_HEIGHTS.map((h, i) => ({ h, on: points >= i + 1 }));
  return SEGMENT_HEIGHTS.slice().reverse().map((h, i) => ({ h, on: points >= 7 - i }));
}

function gameWon(state) {
  return state.players.some((p) => p.points >= POINTS_TO_WIN);
}

// ---- Game badges ---------------------------------------------------------------------------------------------

// Badge states for one player (me = 1 for left, 2 for right): won, lost, current (gold outline: the first game
// not yet played, while the match is still on) or upcoming.
function gameBadges(games, me) {
  const w1 = games.filter((r) => r === 1).length;
  const w2 = games.filter((r) => r === 2).length;
  const over = w1 >= 2 || w2 >= 2;
  const current = over ? -1 : games.indexOf(0);
  return games.map((r, i) => {
    if (r === me) return 'won';
    if (r !== 0) return 'lost';
    return i === current ? 'current' : 'upcoming';
  });
}

// The game in progress (0-2), or -1 once someone has two wins or all three are played.
function currentGame(games) {
  const w1 = games.filter((r) => r === 1).length;
  const w2 = games.filter((r) => r === 2).length;
  return w1 >= 2 || w2 >= 2 ? -1 : games.indexOf(0);
}

// ---- Card detector status (control panel) ----------------------------------------------------------------------
// The detector sends its status every 10 s; no word for 30 s means it isn't running (or OBS isn't).

const DETECTOR_STALE_MS = 30000;

// d: the detector's last status (or null), receivedAt / now: epoch ms. Returns { s, text } for the panel's status
// line: s is on (watching), idle (waiting or quiet), warn (no camera) or off.
function detectorStatus(d, receivedAt, now) {
  if (!d || typeof d !== 'object' || !(now - receivedAt < DETECTOR_STALE_MS) || d.mode === 'stopped') {
    return { s: 'off', text: 'Not running. It starts with OBS (see detector/README.md).' };
  }
  const n = Number(d.shown) || 0;
  const shown = `${n} card${n === 1 ? '' : 's'} shown this game` + (d.last ? `, last ${d.last}` : '');
  const flags = Number(d.flags) || 0;
  const extra = (flags ? ` · ${flags} flag${flags === 1 ? '' : 's'} in this recording` : '')
    + (d.sending === false ? ' · not sending to the overlay' : '');
  switch (d.mode) {
    case 'watching': return { s: 'on', text: `Watching · ${shown}${extra}` };
    case 'quiet': return { s: 'idle', text: `Quiet (board still) · ${shown}${extra}` };
    case 'waiting': return { s: 'idle', text: `Waiting: ${d.why || 'not recording or streaming'}` };
    case 'starting': return { s: 'idle', text: 'Starting…' };
    case 'no camera': return { s: 'warn', text: 'No picture from the overhead camera' };
    case 'no OBS': return { s: 'warn', text: "Can't reach OBS" };
    default: return { s: 'idle', text: String(d.mode || 'Unknown') };
  }
}

// ---- Round timer ---------------------------------------------------------------------------------------------
// The control panel only writes the timer when you start, pause or reset it. While it runs, it holds the time it
// ends (epoch ms) and both pages count down from their own clock (same machine, same clock).

function timerRemaining(timer, now) {
  return timer.running ? timer.endsAt - now : timer.remainingMs;
}

function timerStart(timer, now) {
  if (timer.running) return timer;
  return { ...timer, running: true, endsAt: now + timer.remainingMs };
}

function timerPause(timer, now) {
  if (!timer.running) return timer;
  return { ...timer, running: false, endsAt: 0, remainingMs: timer.endsAt - now };
}

function timerReset(timer, minutes) {
  const m = clampInt(minutes === undefined ? timer.minutes : minutes, 1, 180, DEFAULT_TIMER_MINUTES);
  return { minutes: m, running: false, endsAt: 0, remainingMs: m * 60000 };
}

function pad2(n) {
  return String(n).padStart(2, '0');
}

// "50:00" counting down (rounded up, so it reads 00:00 exactly at time), then "+00:01" counting up in overtime.
function formatClock(ms) {
  if (ms > 0) {
    const s = Math.ceil(ms / 1000);
    return `${pad2(Math.floor(s / 60))}:${pad2(s % 60)}`;
  }
  const s = Math.floor(-ms / 1000);
  return s === 0 ? '00:00' : `+${pad2(Math.floor(s / 60))}:${pad2(s % 60)}`;
}

function isOvertime(ms) {
  return ms <= -1000;
}

// ---- Messages ------------------------------------------------------------------------------------------------

function readMessage(eventData) {
  if (!eventData || eventData.rb !== RB_TAG || typeof eventData.type !== 'string') return null;
  return eventData;
}

function normaliseSpotlight(s) {
  if (!s || typeof s !== 'object' || typeof s.image !== 'string' || !s.image) return { image: '', name: '' };
  return { image: s.image, name: str(s.name, '', 80) };
}

// ---- obs-websocket v5 ------------------------------------------------------------------------------------------

// SHA-256, so authentication works even where crypto.subtle doesn't (OBS serves local files from a non-secure
// origin). Takes and returns byte arrays.
function sha256(bytes) {
  const K = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01,
    0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
    0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08,
    0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
  ];
  const H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
  const len = bytes.length;
  const padded = new Uint8Array(((len + 9 + 63) >> 6) << 6);
  padded.set(bytes);
  padded[len] = 0x80;
  const bits = len * 8;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 8, Math.floor(bits / 0x100000000));
  view.setUint32(padded.length - 4, bits >>> 0);
  const w = new Uint32Array(64);
  const rotr = (x, n) => (x >>> n) | (x << (32 - n));
  for (let off = 0; off < padded.length; off += 64) {
    for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let i = 0; i < 64; i++) {
      const t1 = (h + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) >>> 0;
      const t2 = ((rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0; H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
    H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0; H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
  }
  const out = new Uint8Array(32);
  H.forEach((v, i) => new DataView(out.buffer).setUint32(i * 4, v));
  return out;
}

function utf8(text) {
  return new TextEncoder().encode(text);
}

function base64(bytes) {
  let bin = '';
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

// obs-websocket's auth string: base64(sha256(base64(sha256(password + salt)) + challenge)).
function obsAuth(password, salt, challenge) {
  const secret = base64(sha256(utf8(password + salt)));
  return base64(sha256(utf8(secret + challenge)));
}

// Connects to OBS's WebSocket server and keeps reconnecting. onMessage gets each tournament message; onStatus gets
// 'connecting', 'connected', 'auth-failed' or 'disconnected'. Returns { send(message) }.
function connectObs({ host, port, password, role, onMessage, onStatus, onConnected }) {
  let ws = null;
  let ready = false;
  let retry = 1000;
  let nextId = 1;
  const status = (s, detail) => onStatus && onStatus(s, detail);

  function open() {
    status('connecting');
    try {
      ws = new WebSocket(`ws://${host || '127.0.0.1'}:${port || 4455}`);
    } catch (e) {
      schedule();
      return;
    }
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      if (msg.op === 0) { // Hello
        const identify = { rpcVersion: 1, eventSubscriptions: 1 }; // 1 = General, which carries CustomEvent
        const a = msg.d && msg.d.authentication;
        if (a) identify.authentication = obsAuth(password || '', a.salt, a.challenge);
        ws.send(JSON.stringify({ op: 1, d: identify }));
      } else if (msg.op === 2) { // Identified
        ready = true;
        retry = 1000;
        status('connected');
        if (onConnected) onConnected();
      } else if (msg.op === 5 && msg.d && msg.d.eventType === 'CustomEvent') {
        const m = readMessage(msg.d.eventData);
        if (m && m.from !== role) onMessage(m);
      }
    };
    ws.onclose = (ev) => {
      ready = false;
      // 4009 = authentication failed: a wrong password won't fix itself, so retry slowly.
      if (ev.code === 4009) { status('auth-failed'); retry = 10000; } else status('disconnected');
      schedule();
    };
    ws.onerror = () => {};
  }

  function schedule() {
    setTimeout(open, retry);
    retry = Math.min(retry * 2, 10000);
  }

  open();
  return {
    send(message) {
      if (!ready) return false;
      ws.send(JSON.stringify({
        op: 6,
        d: { requestType: 'BroadcastCustomEvent', requestId: `${role}-${nextId++}`, requestData: { eventData: { rb: RB_TAG, from: role, ...message } } }
      }));
      return true;
    },
    get connected() { return ready; }
  };
}

// Reads a JSON value from localStorage, which can be missing or throw in some contexts.
function loadStored(key) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : null;
  } catch (e) {
    return null;
  }
}

function saveStored(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* storage full or unavailable */ }
}
