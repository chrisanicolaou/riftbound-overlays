// Plays card effects (listed in effects/index.js) over the board. Each effect's script, effects/<id>/effect.js, is
// loaded once when the overlay starts and registers itself with defineCardEffect. Its sound is loaded then too.
//
// An effect is { looks, durationMs, play(stage) }:
//   looks       optional { key: 'Label', ... }: the ways it can look. The list's `look` picks one (default: the first).
//   durationMs  how long it runs, at most CARD_EFFECT_MAX_MS (2 s). The player removes it afterwards.
//   play(stage) sets it up and can return draw(t), which the player calls on every frame with the ms since the start.
// stage is { el, width, height, look, rand, canvas() }: el is an empty box over the whole board (1240×1080), removed
// when the effect ends; canvas() adds a canvas filling it and returns its 2D context.
//
// Effects can overlap (two different cards played close together each play in full).

const CARD_EFFECT_DEFS = {};

function defineCardEffect(id, def) {
  CARD_EFFECT_DEFS[id] = def;
}

// Loads each listed effect's script, which registers it in CARD_EFFECT_DEFS. The overlay's player does this when it
// starts; the control panel does it too, to list each effect's looks for its Test button.
function loadCardEffects(list, base) {
  (list || CARD_EFFECTS).forEach((e) => {
    const s = document.createElement('script');
    s.src = `${base || 'effects/'}${e.id}/effect.js`;
    s.onerror = () => console.warn('[card effects] missing script:', s.src);
    document.head.appendChild(s);
  });
}

// { key: 'Label' } for an effect's looks, once its script has loaded.
function cardEffectLooks(id) {
  return (CARD_EFFECT_DEFS[id] && CARD_EFFECT_DEFS[id].looks) || {};
}

function createEffectPlayer(host, opts) {
  const o = opts || {};
  const base = o.base || 'effects/';
  const list = o.list || CARD_EFFECTS;
  const sounds = {};
  const MAX_AT_ONCE = 3;

  loadCardEffects(list, base);
  list.forEach((e) => {
    if (e.sound) {
      const a = new Audio();
      a.preload = 'auto';
      a.addEventListener('error', () => {
        sounds[e.id] = null;
        console.warn(`[card effects] no sound for ${e.id} yet: add ${base}${e.id}/${e.sound}`);
      }, { once: true });
      a.src = `${base}${e.id}/${e.sound}`;
      sounds[e.id] = a;
    }
  });

  // The look asked for, else the one the list picks, else the effect's first.
  function lookFor(def, ...wants) {
    const keys = def.looks ? Object.keys(def.looks) : [];
    return wants.find((w) => w && keys.includes(w)) || keys[0] || '';
  }

  function playSound(entry, speed) {
    const a = sounds[entry.id];
    if (!a) return;
    const copy = a.cloneNode(); // a fresh element each time, so two plays can overlap
    copy.volume = Math.max(0, Math.min(1, Number.isFinite(entry.volume) ? entry.volume : 1));
    copy.playbackRate = speed;
    copy.play().catch((err) => console.warn(`[card effects] ${entry.id} sound didn't play:`, err.message));
  }

  // Plays an effect by id. extra: { look, speed } (speed below 1 for slow motion, when checking one frame by frame;
  // the sound slows down with it). Returns false if there's no such effect (or its script didn't load).
  function play(id, extra) {
    const x = extra || {};
    const entry = cardEffectById(id, list);
    const def = CARD_EFFECT_DEFS[id];
    if (!entry || !def) {
      console.warn('[card effects] not loaded:', id);
      return false;
    }
    const speed = x.speed > 0 ? x.speed : 1;
    const layers = host.querySelectorAll('.fx__layer');
    for (let i = 0; i <= layers.length - MAX_AT_ONCE; i++) layers[i].remove();

    const el = document.createElement('div');
    el.className = 'fx__layer';
    el.dataset.effect = id;
    host.appendChild(el);
    const stage = {
      el,
      width: host.clientWidth || 1240,
      height: host.clientHeight || 1080,
      look: lookFor(def, x.look, entry.look),
      rand: Math.random,
      canvas() {
        const c = document.createElement('canvas');
        c.width = stage.width;
        c.height = stage.height;
        el.appendChild(c);
        return c.getContext('2d');
      }
    };

    let draw;
    try {
      draw = def.play(stage);
    } catch (err) {
      console.error(`[card effects] ${id} failed:`, err);
      el.remove();
      return false;
    }
    playSound(entry, speed);
    const started = performance.now();
    const ends = Math.min(def.durationMs, CARD_EFFECT_MAX_MS);
    function frame(now) {
      if (!el.isConnected) return; // cleared, or pushed out by newer effects
      const t = (now - started) * speed;
      if (t >= ends) { el.remove(); return; }
      try {
        if (draw) draw(t);
      } catch (err) {
        console.error(`[card effects] ${id} failed:`, err);
        el.remove();
        return;
      }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
    return true;
  }

  return {
    play,
    // Stops every effect showing (the sound carries on).
    clear() { host.querySelectorAll('.fx__layer').forEach((el) => el.remove()); },
    looks: cardEffectLooks,
    list
  };
}
