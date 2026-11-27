// Falling Star (Fury spell: "Do this twice: deal 3 to a unit"). A meteor shower over the board: shooting stars streak
// across it, all from the same direction like a real shower, and two big falling stars, one for each "deal 3", strike
// the board. Each lands with a flash, a star-shaped glint, a shockwave and sparks. Everything draws straight over the
// board (no darkening), and the whole thing is over in 2 s (CARD_EFFECT_MAX_MS).
//
// Timeline (ms), for matching the sound: shooting stars run 0–1400, the strikes land at 600 and 950 (each big star is
// visible for 320 ms before it lands), and the last embers die out by about 1900.

(function () {
  const DURATION = 2000;
  const STRIKES = [600, 950];
  const TRAVEL = 320;       // how long a big star is in the air
  const STRIKE_SPEED = 3.4; // px per ms
  const SHOOTING_END = 1400;
  // How long each part of a strike lasts after it lands.
  const TRAIL_FADE = 200;
  const FLASH = 300;
  const GLINT = 600;
  const GLOW = 800;
  const SMOKE = 700;

  // ---- Looks --------------------------------------------------------------------------------------------------------
  // ribbons: the big stars' trails, widest first. Each is a tapered streak from the head back; offset (px) moves it to
  // one side at the head and spread moves it further at the tail, so the colours fan out like the card's artwork.
  // shade: a soft dark streak under each shooting star, so it still shows up over a light playmat.
  const LOOKS = {
    card: {
      shade: '#170b35',
      ribbons: [
        { color: '#ff4fa8', width: 48, len: 660, alpha: 0.42, offset: -10, spread: -34 },
        { color: '#58dcff', width: 28, len: 580, alpha: 0.55, offset: 8, spread: 26 },
        { color: '#ffc8ec', width: 15, len: 470, alpha: 0.8, offset: 0, spread: 0 },
        { color: '#ffffff', width: 6, len: 360, alpha: 1, offset: 0, spread: 0 }
      ],
      tints: ['#ff6fc0', '#6fe2ff', '#c3a6ff'],
      head: '#ffd9f3', flash: '#ffe6fa', glint: '#ffffff', glow: '#ff5fb6',
      rings: ['#8fe8ff', '#ff8fd2'], ringShape: 'circle',
      sparks: ['#ffffff', '#ff9bd8', '#8fe8ff'], sparkle: 'star'
    },
    fire: {
      shade: '#2a1611',
      smoke: '#2a1611',
      ribbons: [
        { color: '#ff3412', width: 46, len: 620, alpha: 0.45, offset: 0, spread: 0 },
        { color: '#ff8a1c', width: 27, len: 540, alpha: 0.6, offset: 0, spread: 0 },
        { color: '#ffd277', width: 14, len: 430, alpha: 0.85, offset: 0, spread: 0 },
        { color: '#fff8e6', width: 6, len: 320, alpha: 1, offset: 0, spread: 0 }
      ],
      flicker: true,
      tints: ['#ff7a26', '#ff4a18', '#ffb347'],
      head: '#fff0c4', flash: '#ffeccc', glint: '#fff4d8', glow: '#ff4a12',
      rings: ['#ff8a2a', '#ff4a18'], ringShape: 'circle',
      sparks: ['#fff2c2', '#ffb347', '#ff5a1f'], sparkle: 'ember'
    },
    gold: {
      shade: '#070f20',
      ribbons: [
        { color: '#c8aa6e', width: 42, len: 620, alpha: 0.38, offset: 0, spread: 0 },
        { color: '#e6cf9a', width: 24, len: 540, alpha: 0.55, offset: 0, spread: 0 },
        { color: '#f3e2b8', width: 12, len: 430, alpha: 0.85, offset: 0, spread: 0 },
        { color: '#fffaf0', width: 5, len: 330, alpha: 1, offset: 0, spread: 0 }
      ],
      tints: ['#e6cf9a', '#c8aa6e', '#f3e2b8'],
      head: '#fff4dc', flash: '#fff1d2', glint: '#f3e2b8', glow: '#c8aa6e',
      rings: ['#e6cf9a', '#c8aa6e'], ringShape: 'diamond', glintTilt: Math.PI / 4,
      sparks: ['#fff6e0', '#e6cf9a', '#c8aa6e'], sparkle: 'gem'
    }
  };

  // ---- The plan: everything random about one shower, as plain numbers -------------------------------------------
  // rand() returns a number in [0, 1); w and h are the board's size. Times are ms from the start, positions are px.
  function plan(rand, w, h) {
    const between = (lo, hi) => lo + (hi - lo) * rand();
    const angle = (between(30, 38) * Math.PI) / 180; // below the horizontal, heading right and down
    const dir = { x: Math.cos(angle), y: Math.sin(angle) };
    const perp = { x: -dir.y, y: dir.x };

    // Shooting stars: each burns for `life` ms, centred somewhere on the board, busiest mid-shower.
    const shooting = Array.from({ length: 44 }, () => {
      const life = between(250, 450);
      const speed = between(2.4, 3.6);
      const t0 = (SHOOTING_END - life) * ((rand() + rand()) / 2);
      const mx = between(0.02, 1) * w;
      const my = between(-0.05, 0.85) * h;
      const back = (speed * life) / 2;
      return {
        t0, life, speed, x: mx - dir.x * back, y: my - dir.y * back,
        len: between(200, 420), width: between(2, 4), bright: between(0.55, 1), tint: Math.floor(rand() * 3)
      };
    });

    // The two strikes, one on each half of the board (clear of the score bar and the edges), in random order.
    const spots = [
      { x: between(0.2, 0.44) * w, y: between(0.34, 0.72) * h },
      { x: between(0.56, 0.8) * w, y: between(0.34, 0.72) * h }
    ];
    if (rand() < 0.5) spots.reverse();
    const dist = STRIKE_SPEED * TRAVEL;
    const strikes = STRIKES.map((at, i) => {
      const p = spots[i];
      const sx = p.x - dir.x * dist;
      const sy = p.y - dir.y * dist;
      // Sparkles shed from the head as it flies, drifting off to the sides.
      const sparkles = [];
      for (let ts = at - TRAVEL + 60; ts < at; ts += 16) {
        const d = STRIKE_SPEED * (ts - (at - TRAVEL));
        const side = between(-14, 14);
        const drift = between(-0.12, 0.12);
        const lag = between(0.04, 0.12);
        sparkles.push({
          t: ts, life: between(200, 400), size: between(2.5, 6.5), colour: Math.floor(rand() * 3),
          x: sx + dir.x * d + perp.x * side, y: sy + dir.y * d + perp.y * side,
          vx: perp.x * drift - dir.x * lag, vy: perp.y * drift - dir.y * lag
        });
      }
      // Sparks thrown out on impact, half of them onwards (the star's momentum), half all round. They slow down
      // (tau, ms) rather than fall: the camera looks straight down at the table.
      const heading = Math.atan2(dir.y, dir.x);
      const sparks = Array.from({ length: 30 }, (_, k) => {
        const a = k % 2 ? heading + between(-1.3, 1.3) : rand() * Math.PI * 2;
        return {
          ax: Math.cos(a), ay: Math.sin(a), speed: between(0.4, 1.1), tau: between(180, 280),
          life: between(300, 600), size: between(1.4, 3.4), colour: Math.floor(rand() * 3)
        };
      });
      const embers = Array.from({ length: 12 }, () => {
        const a = rand() * Math.PI * 2;
        const r = between(10, 75);
        return {
          x: p.x + Math.cos(a) * r, y: p.y + Math.sin(a) * r, delay: between(40, 140), life: between(500, 800),
          size: between(1.5, 3), phase: rand() * Math.PI * 2, colour: Math.floor(rand() * 3)
        };
      });
      return { at, x: p.x, y: p.y, sx, sy, dist, sparkles, sparks, embers };
    });

    return { dir, perp, shooting, strikes };
  }

  // ---- Drawing helpers --------------------------------------------------------------------------------------------

  const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
  const easeOut = (x) => 1 - Math.pow(1 - clamp01(x), 3);

  const rgbCache = {};
  function rgba(hex, a) {
    let c = rgbCache[hex];
    if (!c) {
      const n = parseInt(hex.slice(1), 16);
      c = rgbCache[hex] = `${(n >> 16) & 255},${(n >> 8) & 255},${n & 255}`;
    }
    return `rgba(${c},${a < 0 ? 0 : a > 1 ? 1 : a})`;
  }

  // A soft round glow, drawn once per colour and stamped with drawImage (much cheaper than a blur).
  function glowSprite(hex) {
    const c = document.createElement('canvas');
    c.width = c.height = 128;
    const g = c.getContext('2d');
    const grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    grad.addColorStop(0, rgba(hex, 1));
    grad.addColorStop(0.22, rgba(hex, 0.6));
    grad.addColorStop(0.55, rgba(hex, 0.16));
    grad.addColorStop(1, rgba(hex, 0));
    g.fillStyle = grad;
    g.fillRect(0, 0, 128, 128);
    return c;
  }

  // A tapered streak from the head (hx, hy) back along -dir, `width` wide at the head and pointed at the tail.
  function ribbon(ctx, hx, hy, dir, perp, len, width, hex, alpha, offset, spread) {
    if (alpha <= 0.003 || len < 2) return;
    const ox = hx + perp.x * (offset || 0);
    const oy = hy + perp.y * (offset || 0);
    const tx = ox - dir.x * len + perp.x * (spread || 0);
    const ty = oy - dir.y * len + perp.y * (spread || 0);
    const half = width / 2;
    const grad = ctx.createLinearGradient(ox, oy, tx, ty);
    grad.addColorStop(0, rgba(hex, alpha));
    grad.addColorStop(0.35, rgba(hex, alpha * 0.55));
    grad.addColorStop(1, rgba(hex, 0));
    ctx.fillStyle = grad;
    ctx.beginPath();
    const ang = Math.atan2(dir.y, dir.x);
    ctx.arc(ox, oy, half, ang - Math.PI / 2, ang + Math.PI / 2);
    ctx.lineTo(tx, ty);
    ctx.closePath();
    ctx.fill();
  }

  // A four-pointed twinkle, r from the centre to each point.
  function twinkle(ctx, x, y, r) {
    ctx.beginPath();
    ctx.moveTo(x, y - r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.quadraticCurveTo(x, y, x, y + r);
    ctx.quadraticCurveTo(x, y, x - r, y);
    ctx.quadraticCurveTo(x, y, x, y - r);
    ctx.fill();
  }

  // The overlay's gem: a diamond, taller than wide.
  function gem(ctx, x, y, r) {
    ctx.beginPath();
    ctx.moveTo(x, y - r);
    ctx.lineTo(x + r * 0.72, y);
    ctx.lineTo(x, y + r);
    ctx.lineTo(x - r * 0.72, y);
    ctx.closePath();
    ctx.fill();
  }

  // A long thin four-armed glint: arms of length `long` (up/down/left/right) and `short` (diagonals).
  function glint(ctx, x, y, long, short, thick, rot) {
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(rot);
    for (let k = 0; k < 4; k++) {
      const len = k % 2 ? long * 0.82 : long;
      ctx.beginPath();
      ctx.moveTo(0, -thick);
      ctx.lineTo(len, 0);
      ctx.lineTo(0, thick);
      ctx.closePath();
      ctx.fill();
      ctx.rotate(Math.PI / 2);
    }
    ctx.rotate(Math.PI / 4);
    for (let k = 0; k < 4; k++) {
      ctx.beginPath();
      ctx.moveTo(0, -thick * 0.6);
      ctx.lineTo(short, 0);
      ctx.lineTo(0, thick * 0.6);
      ctx.closePath();
      ctx.fill();
      ctx.rotate(Math.PI / 2);
    }
    ctx.restore();
  }

  function ring(ctx, shape, x, y, r, width, hex, alpha) {
    if (alpha <= 0.003) return;
    ctx.strokeStyle = rgba(hex, alpha);
    ctx.lineWidth = width;
    ctx.beginPath();
    if (shape === 'diamond') {
      ctx.moveTo(x, y - r * 1.15);
      ctx.lineTo(x + r, y);
      ctx.lineTo(x, y + r * 1.15);
      ctx.lineTo(x - r, y);
      ctx.closePath();
    } else {
      ctx.arc(x, y, r, 0, Math.PI * 2);
    }
    ctx.stroke();
  }

  // ---- The effect -------------------------------------------------------------------------------------------------

  defineCardEffect('falling-star', {
    looks: { card: 'Card art', fire: 'Fiery', gold: 'Overlay gold' },
    durationMs: DURATION,
    strikesMs: STRIKES,
    glowMs: GLOW, // for the tests: the longest-lasting part of a strike, besides its embers
    plan,

    play(stage) {
      const L = LOOKS[stage.look] || LOOKS.card;
      const W = stage.width;
      const H = stage.height;
      const p = plan(stage.rand, W, H);
      const { dir, perp } = p;
      const ctx = stage.canvas();

      const sprites = {};
      const sprite = (hex) => sprites[hex] || (sprites[hex] = glowSprite(hex));
      const stamp = (hex, x, y, r, a) => {
        if (a <= 0.003) return;
        ctx.globalAlpha = clamp01(a);
        ctx.drawImage(sprite(hex), x - r, y - r, r * 2, r * 2);
        ctx.globalAlpha = 1;
      };
      return function draw(t) {
        ctx.clearRect(0, 0, W, H);
        ctx.globalCompositeOperation = 'source-over';

        // Shooting stars in flight: brightest mid-flight, burning out before they land.
        const streaks = [];
        p.shooting.forEach((m) => {
          const tau = t - m.t0;
          if (tau < 0 || tau > m.life) return;
          const env = Math.sin((Math.PI * tau) / m.life);
          streaks.push({
            m, a: env * m.bright,
            hx: m.x + dir.x * m.speed * tau, hy: m.y + dir.y * m.speed * tau,
            len: Math.min(m.speed * tau, m.len) * (0.5 + 0.5 * env)
          });
        });

        // Their shade, and the fiery look's smoke trails, drawn dark, under the light.
        streaks.forEach((s) => ribbon(ctx, s.hx, s.hy, dir, perp, s.len * 1.05, s.m.width * 6, L.shade, s.a * 0.32, 0, 0));

        if (L.smoke) {
          p.strikes.forEach((s) => {
            const t0 = s.at - TRAVEL;
            if (t < t0 || t > s.at + SMOKE) return;
            const flying = t < s.at;
            const d = flying ? STRIKE_SPEED * (t - t0) : s.dist;
            const fade = flying ? 1 : 1 - (t - s.at) / SMOKE;
            ribbon(ctx, s.sx + dir.x * d, s.sy + dir.y * d, dir, perp, Math.min(d, 760), 40 + 30 * (1 - fade), L.smoke, 0.34 * fade, 0, 0);
          });
        }

        ctx.globalCompositeOperation = 'lighter';

        // Each strike lights up the board around it for a moment.
        p.strikes.forEach((s) => {
          const since = t - s.at;
          if (since >= 0 && since < FLASH) stamp(L.flash, s.x, s.y, 420, 0.24 * Math.pow(1 - since / FLASH, 2));
        });

        // Shooting stars: a thin bright core in a coloured haze.
        streaks.forEach((s) => {
          const tint = L.tints[s.m.tint];
          ribbon(ctx, s.hx, s.hy, dir, perp, s.len, s.m.width * 3.6, tint, s.a * 0.55, 0, 0);
          ribbon(ctx, s.hx, s.hy, dir, perp, s.len * 0.8, s.m.width, '#ffffff', s.a, 0, 0);
          stamp(tint, s.hx, s.hy, s.m.width * 7, s.a * 0.9);
        });

        // The two falling stars: in flight, then landing.
        p.strikes.forEach((s) => {
          const t0 = s.at - TRAVEL;
          if (t < t0) return;
          const since = t - s.at;

          if (since < TRAIL_FADE) {
            const flying = since < 0;
            const d = flying ? STRIKE_SPEED * (t - t0) : s.dist;
            const hx = s.sx + dir.x * d;
            const hy = s.sy + dir.y * d;
            const k = flying ? 1 : 1 - since / TRAIL_FADE; // the trail fades once it's down
            const fadeIn = clamp01((t - t0) / 60);
            const flick = L.flicker ? 1 + 0.12 * Math.sin(t * 0.09) + 0.08 * Math.sin(t * 0.23) : 1;
            L.ribbons.forEach((rb) => {
              ribbon(ctx, hx, hy, dir, perp, Math.min(d, rb.len) * (0.55 + 0.45 * k), rb.width * flick,
                rb.color, rb.alpha * k * fadeIn, rb.offset, rb.spread);
            });
            stamp(L.head, hx, hy, 74 * flick, 0.85 * k * fadeIn);
            stamp('#ffffff', hx, hy, 18, k * fadeIn);
          }

          // Sparkles shed along the way.
          s.sparkles.forEach((sp) => {
            const dt = t - sp.t;
            if (dt < 0 || dt > sp.life) return;
            const a = 1 - dt / sp.life;
            const x = sp.x + sp.vx * dt;
            const y = sp.y + sp.vy * dt;
            const hex = L.sparks[sp.colour];
            ctx.fillStyle = hex;
            ctx.globalAlpha = a;
            if (L.sparkle === 'star') twinkle(ctx, x, y, sp.size * (0.6 + 0.4 * a));
            else if (L.sparkle === 'gem') gem(ctx, x, y, sp.size * 0.8);
            else { ctx.beginPath(); ctx.arc(x, y, sp.size * 0.45, 0, Math.PI * 2); ctx.fill(); }
            ctx.globalAlpha = 1;
            if (L.sparkle === 'ember') stamp(hex, x, y, sp.size * 2.6, a * 0.5);
          });

          if (since < 0) return;

          // Impact: a flash, a glint, two shockwaves, sparks, and a glow that lingers with a few embers.
          if (since < FLASH) {
            const q = since / FLASH;
            stamp(L.flash, s.x, s.y, 90 + 260 * easeOut(q), Math.pow(1 - q, 2));
            stamp('#ffffff', s.x, s.y, 36 + 50 * q, Math.pow(1 - q, 3));
          }
          if (since < GLINT) {
            const g = since < 90 ? easeOut(since / 90) : 1 - Math.pow((since - 90) / (GLINT - 90), 1.6);
            ctx.fillStyle = L.glint;
            ctx.globalAlpha = clamp01(g * 1.2);
            glint(ctx, s.x, s.y, 250 * g, 105 * g, 1.5 + 6 * g, (L.glintTilt || 0) + since * 0.0005);
            ctx.globalAlpha = 1;
            stamp(L.glint, s.x, s.y, 60 * g, 0.8 * g);
          }
          [{ delay: 0, max: 260, w: 14, hex: L.rings[0], life: 480 }, { delay: 70, max: 170, w: 7, hex: L.rings[1], life: 420 }]
            .forEach((r) => {
              const q = (since - r.delay) / r.life;
              if (q < 0 || q >= 1) return;
              ring(ctx, L.ringShape, s.x, s.y, 22 + r.max * easeOut(q), 1 + r.w * (1 - q), r.hex, 0.9 * (1 - q));
            });
          ctx.lineCap = 'round';
          s.sparks.forEach((sk) => {
            if (since > sk.life) return;
            const at = (dt) => sk.speed * sk.tau * (1 - Math.exp(-Math.max(0, dt) / sk.tau));
            const d1 = at(since);
            const d0 = at(since - 34);
            ctx.strokeStyle = rgba(L.sparks[sk.colour], 1 - since / sk.life);
            ctx.lineWidth = sk.size;
            ctx.beginPath();
            ctx.moveTo(s.x + sk.ax * d0, s.y + sk.ay * d0);
            ctx.lineTo(s.x + sk.ax * d1 + 0.01, s.y + sk.ay * d1);
            ctx.stroke();
          });
          if (since < GLOW) stamp(L.glow, s.x, s.y, 130, 0.6 * Math.pow(1 - since / GLOW, 1.5));
          s.embers.forEach((e) => {
            const dt = since - e.delay;
            if (dt < 0 || dt > e.life) return;
            const a = Math.sin((Math.PI * dt) / e.life) * (0.6 + 0.4 * Math.sin(e.phase + dt * 0.012));
            const hex = L.sparks[e.colour];
            ctx.fillStyle = hex;
            ctx.globalAlpha = clamp01(a);
            ctx.beginPath();
            ctx.arc(e.x, e.y, e.size, 0, Math.PI * 2);
            ctx.fill();
            ctx.globalAlpha = 1;
            stamp(hex, e.x, e.y, e.size * 4, a * 0.5);
          });
        });

        ctx.globalCompositeOperation = 'source-over';
      };
    }
  });
})();
