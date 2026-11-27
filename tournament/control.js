// Tournament control panel. Holds the match state (saved in this page's local storage), sends the whole state to
// the overlay on every change, and answers the overlay's "hello" when it (re)connects. Played cards go from the card
// detector straight to the overlay; the panel isn't involved.

(function () {
  const cfg = window.RB_CONFIG || {};
  const legends = (window.RB_LEGENDS || []).slice().sort((a, b) => a.legend.localeCompare(b.legend) || a.title.localeCompare(b.title));
  const STATE_KEY = 'rbTournamentControlState';
  const CUSTOM = 'custom';

  let state = normaliseState(loadStored(STATE_KEY));

  const $ = (id) => document.getElementById(id);
  const players = [...document.querySelectorAll('.player')];
  const sides = [...document.querySelectorAll('.score__side')];

  // ---- Sending --------------------------------------------------------------------------------------------------

  let sendTimer = null;
  function commit(immediate) {
    saveStored(STATE_KEY, state);
    render();
    clearTimeout(sendTimer);
    // Typing is sent a moment after the last keystroke; buttons go straight away.
    if (immediate) sendState(); else sendTimer = setTimeout(sendState, 150);
  }
  function sendState() { link.send({ type: 'state', state }); }

  // ---- Rendering ------------------------------------------------------------------------------------------------

  function setValue(el, v) {
    if (document.activeElement !== el && el.value !== v) el.value = v;
  }

  function legendIndex(p) {
    return legends.findIndex((l) => l.legend === p.legend && l.title === p.title);
  }

  function render() {
    const cur = currentGame(state.games);
    sides.forEach((side, i) => {
      const p = state.players[i];
      side.querySelector('[data-field="who"]').textContent = p.name || (i ? 'Right' : 'Left');
      const num = side.querySelector('[data-field="points"]');
      num.textContent = p.points;
      num.classList.toggle('is-max', p.points >= POINTS_TO_WIN);
      side.querySelector('[data-act="won-game"]').disabled = cur === -1;
    });
    $('gameHint').textContent = cur === -1 ? 'Match over. "New match" starts the next one.' : `Game ${cur + 1} in progress. "Won game" records it and sets points to 0.`;

    const toggle = $('timerToggle');
    toggle.textContent = state.timer.running ? 'Pause' : 'Start';
    setValue($('timerMinutes'), String(state.timer.minutes));
    tick();

    setValue($('round'), state.round);
    [...$('chat').children].forEach((b) => b.classList.toggle('is-on', (b.dataset.chat === 'on') === state.chat));
    [...$('effects').children].forEach((b) => b.classList.toggle('is-on', (b.dataset.effects === 'on') === state.effects));

    gameRows.forEach((row, i) => {
      row.el.classList.toggle('is-current', i === cur);
      row.buttons.forEach((b) => {
        const r = Number(b.dataset.result);
        b.classList.toggle('is-on', state.games[i] === r && r === 0);
        b.classList.toggle('is-won-l', state.games[i] === 1 && r === 1);
        b.classList.toggle('is-won-r', state.games[i] === 2 && r === 2);
      });
    });

    players.forEach((el, i) => {
      const p = state.players[i];
      setValue(el.querySelector('[data-field="name"]'), p.name);
      const pick = el.querySelector('[data-field="legendPick"]');
      const idx = legendIndex(p);
      const custom = el.dataset.custom === '1' || idx === -1;
      if (document.activeElement !== pick) pick.value = custom ? CUSTOM : String(idx);
      el.querySelector('[data-field="custom"]').hidden = !custom;
      setValue(el.querySelector('[data-field="legend"]'), p.legend);
      setValue(el.querySelector('[data-field="title"]'), p.title);
    });

    setValue($('evStore'), state.event.store);
    setValue($('evSet'), state.event.set);
    setValue($('evName'), state.event.name);
  }

  function tick() {
    const ms = timerRemaining(state.timer, Date.now());
    $('clock').textContent = formatClock(ms);
    $('clock').classList.toggle('is-overtime', isOvertime(ms));
  }
  setInterval(tick, 200);

  // ---- Building the dynamic bits ----------------------------------------------------------------------------------

  const gameRows = [0, 1, 2].map((i) => {
    const el = document.createElement('div');
    el.className = 'game';
    el.innerHTML = `<span class="game__label">Game ${i + 1}</span><div class="seg">` +
      '<button type="button" data-result="0">Not played</button>' +
      '<button type="button" data-result="1" data-side="0">Left</button>' +
      '<button type="button" data-result="2" data-side="1">Right</button></div>';
    $('games').appendChild(el);
    const buttons = [...el.querySelectorAll('button')];
    buttons.forEach((b) => b.addEventListener('click', () => {
      state.games[i] = Number(b.dataset.result);
      commit(true);
    }));
    return { el, buttons };
  });

  players.forEach((el, i) => {
    const pick = el.querySelector('[data-field="legendPick"]');
    pick.innerHTML = legends.map((l, j) => `<option value="${j}">${escapeHtml(l.legend)}, ${escapeHtml(l.title)}</option>`).join('') +
      `<option value="${CUSTOM}">Custom…</option>`;
    pick.addEventListener('change', () => {
      if (pick.value === CUSTOM) {
        el.dataset.custom = '1';
      } else {
        el.dataset.custom = '';
        const l = legends[Number(pick.value)];
        state.players[i].legend = l.legend;
        state.players[i].title = l.title;
      }
      commit(true);
    });
    ['name', 'legend', 'title'].forEach((f) => {
      el.querySelector(`[data-field="${f}"]`).addEventListener('input', (e) => {
        state.players[i][f] = e.target.value;
        commit(false);
      });
    });
  });

  sides.forEach((side, i) => {
    side.querySelectorAll('[data-act="points"]').forEach((b) => b.addEventListener('click', () => {
      const p = state.players[i];
      p.points = Math.max(0, Math.min(POINTS_TO_WIN, p.points + Number(b.dataset.delta)));
      commit(true);
    }));
    side.querySelector('[data-act="won-game"]').addEventListener('click', () => {
      const cur = currentGame(state.games);
      if (cur === -1) return;
      state.games[cur] = i + 1;
      state.players.forEach((p) => { p.points = 0; });
      commit(true);
    });
  });

  $('timerToggle').addEventListener('click', () => {
    const now = Date.now();
    state.timer = state.timer.running ? timerPause(state.timer, now) : timerStart(state.timer, now);
    commit(true);
  });
  $('timerReset').addEventListener('click', () => {
    state.timer = timerReset(state.timer, $('timerMinutes').value);
    commit(true);
  });
  $('timerMinutes').addEventListener('change', (e) => {
    // A new length applies straight away only while the timer is stopped at full time; otherwise on the next Reset.
    const m = clampInt(e.target.value, 1, 180, state.timer.minutes);
    const untouched = !state.timer.running && state.timer.remainingMs === state.timer.minutes * 60000;
    state.timer = untouched ? timerReset(state.timer, m) : { ...state.timer, minutes: m };
    commit(true);
  });

  $('round').addEventListener('input', (e) => { state.round = e.target.value; commit(false); });
  [...$('chat').children].forEach((b) => b.addEventListener('click', () => {
    state.chat = b.dataset.chat === 'on';
    commit(true);
  }));
  [['evStore', 'store'], ['evSet', 'set'], ['evName', 'name']].forEach(([id, f]) => {
    $(id).addEventListener('input', (e) => { state.event[f] = e.target.value; commit(false); });
  });

  $('newMatch').addEventListener('click', () => {
    state.players.forEach((p) => { p.points = 0; });
    state.games = [0, 0, 0];
    state.timer = timerReset(state.timer);
    commit(true);
  });

  // ---- Card effects ----
  // On/Off is part of the match state. Test sends the effect's card to the overlay just as the detector would (its
  // sample picture and name), plus the look picked here, so it goes through OBS and the overlay's real path: with
  // effects off, only the card shows. The looks come from the effects' own scripts, loaded here just to list them.
  [...$('effects').children].forEach((b) => b.addEventListener('click', () => {
    state.effects = b.dataset.effects === 'on';
    commit(true);
  }));
  loadCardEffects(CARD_EFFECTS);
  CARD_EFFECTS.forEach((e) => $('effectPick').add(new Option(e.cards[0], e.id)));
  function fillEffectLooks() {
    const e = cardEffectById($('effectPick').value);
    const looks = e ? cardEffectLooks(e.id) : {};
    const sel = $('effectLook');
    sel.innerHTML = '';
    Object.entries(looks).forEach(([key, label]) => sel.add(new Option(key === e.look ? `${label} (in use)` : label, key)));
    sel.hidden = !sel.options.length;
    if (e && looks[e.look]) sel.value = e.look;
  }
  $('effectPick').addEventListener('change', fillEffectLooks);
  window.addEventListener('load', fillEffectLooks); // the effects' scripts load after this one
  fillEffectLooks();
  $('effectTest').addEventListener('click', () => {
    const e = cardEffectById($('effectPick').value);
    if (!e) return;
    const look = $('effectLook').value;
    const lookName = look ? ` (${cardEffectLooks(e.id)[look]})` : '';
    const at = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    if (!link.send({ type: 'spotlight', spotlight: { image: e.sample || '', name: e.cards[0], look } })) {
      $('effectHint').textContent = `Not sent (${at}): the panel isn't connected to OBS.`;
      return;
    }
    $('effectHint').textContent = state.effects ? `Sent ${e.cards[0]}${lookName} at ${at}.`
      : `Sent ${e.cards[0]} at ${at}, but effects are off, so only the card shows.`;
  });

  // ---- Roulette wheel ----
  // The panel decides the spin (with the browser's secure random numbers) and the overlay shows it. The button stays
  // off until the wheel has gone.
  function secureRandom() {
    if (window.crypto && crypto.getRandomValues) return crypto.getRandomValues(new Uint32Array(1))[0] / 4294967296;
    return Math.random();
  }
  $('spinWheel').addEventListener('click', () => {
    const btn = $('spinWheel');
    if (!link.send({ type: 'wheel', wheel: { pocket: pickWheelPocket(secureRandom) } })) return;
    btn.disabled = true;
    setTimeout(() => { btn.disabled = false; }, WHEEL_SETTLE_MAX_MS + WHEEL_HOLD_MS + WHEEL_FADE_MS);
  });

  function escapeHtml(s) {
    return s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  }

  // ---- Connection -----------------------------------------------------------------------------------------------

  const STATUS = {
    connecting: 'Connecting to OBS…',
    connected: 'Connected to OBS',
    disconnected: 'Can\'t reach OBS. Is its WebSocket server on (Tools > WebSocket Server Settings)?',
    'auth-failed': 'OBS refused the password. Check config.js.'
  };
  // ---- Card detector --------------------------------------------------------------------------------------------

  let detector = null;
  let detectorAt = 0;
  function renderDetector() {
    const st = detectorStatus(detector, detectorAt, Date.now());
    $('det').dataset.s = st.s;
    $('detText').textContent = st.text;
  }
  setInterval(renderDetector, 2000);

  function flag() {
    const note = $('flagNote').value.trim();
    const running = detectorStatus(detector, detectorAt, Date.now()).s !== 'off';
    const at = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    if (!link.send({ type: 'flag', flag: { note } })) {
      $('flagHint').textContent = `Not flagged (${at}): the panel isn't connected to OBS.`;
      return;
    }
    $('flagNote').value = '';
    $('flagHint').textContent = running ? `Flagged at ${at}${note ? `: ${note}` : ''}.`
      : `Flagged at ${at}, but the detector isn't running, so nothing was recorded.`;
  }
  $('flagBtn').addEventListener('click', flag);
  $('flagNote').addEventListener('keydown', (e) => { if (e.key === 'Enter') flag(); });

  const link = connectObs({
    host: cfg.obsHost, port: cfg.obsPort, password: cfg.obsPassword, role: 'control',
    onMessage(m) {
      if (m.type === 'hello') sendState();
      if (m.type === 'detector' && m.detector && typeof m.detector === 'object') {
        detector = m.detector;
        detectorAt = Date.now();
        renderDetector();
      }
    },
    onStatus(s) {
      $('status').dataset.s = s;
      $('statusText').textContent = STATUS[s] || s;
    },
    onConnected() { sendState(); }
  });

  render();
})();
