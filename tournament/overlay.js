// Tournament overlay: listens to the control panel through OBS's WebSocket server and draws the match state.
// It keeps the last state it was sent, so a reload, or opening it before the control panel, still shows the right
// match. Played cards from the card detector fade in over the bottom right for a few seconds, and "Spin wheel" in the
// panel spins a roulette wheel in the middle (wheel.js). With ?preview (in a normal browser) it shows camera stand-ins
// and works without OBS.

(function () {
  const cfg = window.RB_CONFIG || {};
  const preview = /[?&]preview\b/.test(location.search);
  const STATE_KEY = 'rbTournamentOverlayState';

  let state = normaliseState(loadStored(STATE_KEY) || (preview ? sampleState() : defaultState()));

  const $ = (id) => document.getElementById(id);
  const root = $('ov');
  if (preview) root.classList.add('is-preview');

  // Builds the score segments and game badges once; render() only toggles classes and text.
  const segs = { left: [], right: [] };
  [['left', 'p1Segs'], ['right', 'p2Segs']].forEach(([side, id]) => {
    scoreSegments(0, side).forEach((s) => {
      const el = document.createElement('span');
      el.className = 'seg';
      el.style.height = `${s.h}px`;
      $(id).appendChild(el);
      segs[side].push(el);
    });
  });
  const cards = [...document.querySelectorAll('.card')];
  const badges = cards.map((card) => {
    const box = card.querySelector('[data-field="games"]');
    return [1, 2, 3].map((n) => {
      const el = document.createElement('span');
      el.className = 'badge';
      el.textContent = `Game ${n}`;
      box.appendChild(el);
      return el;
    });
  });

  function setText(el, text) {
    if (el.textContent !== text) el.textContent = text;
  }

  function render() {
    const s = state;
    setText($('p1Points'), String(s.players[0].points));
    setText($('p2Points'), String(s.players[1].points));
    ['left', 'right'].forEach((side, i) => {
      scoreSegments(s.players[i].points, side).forEach((seg, j) => segs[side][j].classList.toggle('is-on', seg.on));
    });
    $('goal').classList.toggle('is-won', gameWon(s));

    cards.forEach((card, i) => {
      const p = s.players[i];
      setText(card.querySelector('[data-field="legend"]'), p.legend);
      setText(card.querySelector('[data-field="title"]'), p.title);
      setText(card.querySelector('[data-field="name"]'), p.name);
      gameBadges(s.games, i + 1).forEach((b, j) => { badges[i][j].className = `badge badge--${b}`; });
    });

    setText($('store'), s.event.store);
    setText($('set'), s.event.set);
    setText($('eventName'), s.event.name);
    setText($('round'), s.round);

    $('chat').hidden = !s.chat;
    root.classList.toggle('chat-on', s.chat);
    tick();
  }

  // ---- Played cards ----
  // Each card fades in, holds, then fades out. A newer card cross-fades over the one showing and restarts the hold.
  const HOLD_MS = Number.isFinite(cfg.cardHoldMs) ? cfg.cardHoldMs : CARD_HOLD_MS;
  const FADE_IN_MS = 360;
  let holdTimer = null;
  let cardSeq = 0;

  function showCard(spot) {
    if (!spot.image) return;
    const seq = ++cardSeq;
    const img = new Image();
    img.alt = spot.name;
    img.src = spot.image;
    // Waits for the image so it never fades in half-loaded. One that can't load is ignored, like an unsure detection.
    img.decode().then(() => {
      if (seq !== cardSeq) return; // a newer card arrived while this one loaded
      const box = $('played');
      [...box.children].forEach(hideCard);
      const card = document.createElement('div');
      card.className = 'played__card';
      card.appendChild(img);
      box.appendChild(card);
      void card.offsetWidth; // start from the hidden state so the fade runs
      card.classList.add('is-in');
      clearTimeout(holdTimer);
      holdTimer = setTimeout(() => hideCard(card), FADE_IN_MS + HOLD_MS);
    }, () => console.warn('[tournament overlay] card image failed to load:', spot.name || spot.image.slice(0, 80)));
  }

  function hideCard(card) {
    if (card.classList.contains('is-out')) return;
    card.classList.remove('is-in');
    card.classList.add('is-out');
    setTimeout(() => card.remove(), 500);
  }

  function tick() {
    const ms = timerRemaining(state.timer, Date.now());
    setText($('clock'), formatClock(ms));
    $('clock').classList.toggle('is-overtime', isOvertime(ms));
  }
  setInterval(tick, 200);

  // ---- Roulette wheel ----
  const wheel = createWheel($('wheel'));

  function onMessage(m) {
    if (m.type === 'state') {
      state = normaliseState(m.state);
      saveStored(STATE_KEY, state);
      render();
    } else if (m.type === 'spotlight') {
      showCard(normaliseSpotlight(m.spotlight));
    } else if (m.type === 'wheel') {
      const w = normaliseWheel(m.wheel);
      if (w) wheel.spin(w.pocket);
    }
  }

  // For testing in the browser console (or OBS's Interact window): setCard('cards/seal-of-discord.png'),
  // spinWheel() for a random spin or spinWheel(17) to land on 17.
  window.setCard = (image, name) => onMessage({ type: 'spotlight', spotlight: { image, name } });
  window.setOverlayState = (s) => onMessage({ type: 'state', state: s });
  window.spinWheel = (pocket) => onMessage({ type: 'wheel', wheel: { pocket: pocket || pickWheelPocket(Math.random) } });
  // In preview, clicking anywhere spins the wheel.
  if (preview) root.addEventListener('click', () => window.spinWheel());

  render();

  const link = connectObs({
    host: cfg.obsHost, port: cfg.obsPort, password: cfg.obsPassword, role: 'overlay',
    onMessage,
    onStatus: (s) => console.log('[tournament overlay] OBS WebSocket:', s),
    onConnected: () => link.send({ type: 'hello' })
  });

  function sampleState() {
    const s = defaultState();
    s.players[0] = { name: 'Player', legend: "Kai'Sa", title: 'Daughter of the Void', points: 5 };
    s.players[1] = { name: 'Opponent', legend: 'Kennen', title: 'Heart of the Tempest', points: 3 };
    s.games = [1, 2, 0];
    s.event = { store: 'Store name', set: 'Vendetta', name: "Summoners' Skirmish 1" };
    s.chat = true;
    return s;
  }
})();
