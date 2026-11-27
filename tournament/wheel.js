// Roulette wheel for the coin flip, drawn in the middle of the overlay in its navy and gold. The control panel picks
// the pocket; this file only draws and animates it: wheelPlan and wheelPose (shared.js) say where the wheel and ball
// are on each frame.

function createWheel(host) {
  const R = 320;          // the wheel's radius, in px (the SVGs are drawn 1 unit = 1 px)
  const STEP = 360 / 37;
  const look = navyGold();

  host.innerHTML =
    '<div class="wheel__disc">' +
      `<svg class="wheel__bowl" viewBox="${-R} ${-R} ${2 * R} ${2 * R}" aria-hidden="true">${look.bowl}</svg>` +
      `<svg class="wheel__rotor" viewBox="${-R} ${-R} ${2 * R} ${2 * R}" aria-hidden="true">${look.rotor}` +
        `<g class="wheel__glow"><path d="${sector(look.glow[0], look.glow[1], -STEP / 2, STEP / 2)}"/></g></svg>` +
      `<svg class="wheel__sheen" viewBox="${-R} ${-R} ${2 * R} ${2 * R}" aria-hidden="true">${sheen()}</svg>` +
      '<div class="wheel__shadow"></div><div class="wheel__ball"></div>' +
    '</div>' +
    '<div class="wheel__result"><span class="wheel__word"></span></div>';

  const rotor = host.querySelector('.wheel__rotor');
  const glow = host.querySelector('.wheel__glow');
  const ball = host.querySelector('.wheel__ball');
  const shadow = host.querySelector('.wheel__shadow');
  const result = host.querySelector('.wheel__result');
  const word = host.querySelector('.wheel__word');

  let plan = null;
  let started = 0;
  let frame = 0;
  let timers = [];

  function place(pose) {
    rotor.style.transform = `rotate(${pose.wheel}deg)`;
    const r = look.track + (look.pocket - look.track) * pose.drop;
    const a = (pose.ball * Math.PI) / 180;
    const x = r * Math.sin(a);
    const y = -r * Math.cos(a);
    // Mid-hop the ball comes towards the camera: a little bigger, with its shadow further away and fainter.
    ball.style.transform = `translate(${x}px, ${y}px) scale(${1 + 0.4 * pose.hop})`;
    shadow.style.transform = `translate(${x + 2 + 7 * pose.hop}px, ${y + 3 + 11 * pose.hop}px) scale(${1 + 0.3 * pose.hop})`;
    shadow.style.opacity = String(0.55 - 0.3 * pose.hop);
  }

  function loop(now) {
    const t = now - started;
    const pose = wheelPose(plan, t);
    place(pose);
    if (pose.settled && !host.classList.contains('is-landed')) land();
    frame = requestAnimationFrame(loop);
  }

  function land() {
    host.classList.add('is-landed');
    glow.setAttribute('transform', `rotate(${plan.slot * STEP})`);
    word.textContent = plan.colour === 'red' ? 'Red' : 'Black';
    result.dataset.colour = plan.colour;
    timers.push(setTimeout(hide, WHEEL_HOLD_MS));
  }

  function hide() {
    host.classList.remove('is-in');
    host.classList.add('is-out');
    timers.push(setTimeout(stop, WHEEL_FADE_MS));
  }

  function stop() {
    cancelAnimationFrame(frame);
    timers.forEach(clearTimeout);
    timers = [];
    host.hidden = true;
    host.classList.remove('is-in', 'is-out', 'is-landed');
  }

  function spin(pocket) {
    stop(); // a new spin replaces one that's still showing, so the overlay always matches the panel
    plan = wheelPlan(pocket, Math.random);
    host.hidden = false;
    place(wheelPose(plan, 0));
    void host.offsetWidth; // start from the hidden state so the fade runs
    host.classList.add('is-in');
    started = performance.now();
    frame = requestAnimationFrame(loop);
  }

  return { spin };

  // ---- Drawing helpers -------------------------------------------------------------------------------------------

  function pt(r, deg) {
    const a = (deg * Math.PI) / 180;
    return `${(r * Math.sin(a)).toFixed(2)} ${(-r * Math.cos(a)).toFixed(2)}`;
  }
  // A ring segment between radii r1 < r2, from angle a1 to a2 (clockwise).
  function sector(r1, r2, a1, a2) {
    const big = a2 - a1 > 180 ? 1 : 0;
    return `M${pt(r2, a1)}A${r2} ${r2} 0 ${big} 1 ${pt(r2, a2)}L${pt(r1, a2)}A${r1} ${r1} 0 ${big} 0 ${pt(r1, a1)}Z`;
  }
  function spoke(r1, r2, deg) { return `M${pt(r1, deg)}L${pt(r2, deg)}`; }
  // A diamond centred at radius r: long along the radius (radial) or across it.
  function diamond(r, deg, long, wide, radial) {
    const [l, w] = radial ? [long, wide] : [wide, long];
    return `M${pt(r + l / 2, deg)}L${pt(Math.hypot(r, w / 2), deg + (Math.atan2(w / 2, r) * 180) / Math.PI)}` +
      `L${pt(r - l / 2, deg)}L${pt(Math.hypot(r, w / 2), deg - (Math.atan2(w / 2, r) * 180) / Math.PI)}Z`;
  }
  function pockets(r1, r2, fill) {
    return WHEEL_ORDER.map((n, i) => `<path d="${sector(r1, r2, (i - 0.5) * STEP, (i + 0.5) * STEP)}" fill="${fill[pocketColour(n)]}"/>`).join('');
  }
  function frets(r1, r2, attrs) {
    return `<path ${attrs} d="${WHEEL_ORDER.map((_, i) => spoke(r1, r2, (i + 0.5) * STEP)).join('')}"/>`;
  }
  function deflectors(r, fill) {
    return [0, 1, 2, 3, 4, 5, 6, 7].map((k) => `<path d="${diamond(r, 22.5 + k * 45, k % 2 ? 26 : 16, k % 2 ? 12 : 22, true)}" fill="${fill}"/>`).join('');
  }
  // Light from the top left, over the whole wheel. It doesn't turn, so the rotor seems to turn under the light.
  function sheen() {
    return '<defs><radialGradient id="wh-sheen" cx="-120" cy="-150" r="420" gradientUnits="userSpaceOnUse">' +
      '<stop offset="0" stop-color="#fff" stop-opacity=".16"/><stop offset=".55" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>' +
      `<circle r="${R}" fill="url(#wh-sheen)"/>`;
  }

  // ---- The wheel itself: the overlay's navy and gold, plain pockets ----------------------------------------------
  function navyGold() {
    const gold = 'url(#ow-gold)';
    const bowl =
      '<defs>' +
        '<linearGradient id="ow-gold" x1="0" y1="-320" x2="0" y2="320" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#f3e2b8"/><stop offset=".5" stop-color="#c8aa6e"/><stop offset="1" stop-color="#e6cf9a"/></linearGradient>' +
        '<radialGradient id="ow-rim" r="320" gradientUnits="userSpaceOnUse"><stop offset=".9" stop-color="#13284a"/><stop offset="1" stop-color="#0c1a33"/></radialGradient>' +
        '<radialGradient id="ow-track" r="300" gradientUnits="userSpaceOnUse"><stop offset=".87" stop-color="#13284a"/><stop offset=".95" stop-color="#0c1a33"/><stop offset="1" stop-color="#050a16"/></radialGradient>' +
        '<radialGradient id="ow-cone" r="262" gradientUnits="userSpaceOnUse"><stop offset=".85" stop-color="#0c1a33"/><stop offset="1" stop-color="#1d3964"/></radialGradient>' +
        '<linearGradient id="ow-gem" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f3e2b8"/><stop offset="1" stop-color="#c8aa6e"/></linearGradient>' +
      '</defs>' +
      `<circle r="320" fill="url(#ow-rim)"/>` +
      `<circle r="316" fill="none" stroke="${gold}" stroke-width="3"/>` +
      '<circle r="300" fill="url(#ow-track)"/>' +
      '<circle r="300" fill="none" stroke="#c8aa6e" stroke-opacity=".55" stroke-width="1.5"/>' +
      '<circle r="262" fill="url(#ow-cone)"/>' +
      '<circle r="262" fill="none" stroke="#c8aa6e" stroke-opacity=".4" stroke-width="1"/>' +
      `<g filter="drop-shadow(0 0 4px #c8aa6e99)">${deflectors(242, 'url(#ow-gem)')}</g>`;
    const rotor =
      '<defs>' +
        '<radialGradient id="ow-red" r="222" gradientUnits="userSpaceOnUse"><stop offset=".68" stop-color="#d4434c"/><stop offset="1" stop-color="#8e1d26"/></radialGradient>' +
        '<radialGradient id="ow-black" r="222" gradientUnits="userSpaceOnUse"><stop offset=".68" stop-color="#1e2433"/><stop offset="1" stop-color="#05070c"/></radialGradient>' +
        '<radialGradient id="ow-green" r="222" gradientUnits="userSpaceOnUse"><stop offset=".68" stop-color="#34c47f"/><stop offset="1" stop-color="#10603b"/></radialGradient>' +
        '<radialGradient id="ow-hub" r="150" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#1d3964"/><stop offset=".7" stop-color="#13284a"/><stop offset="1" stop-color="#0c1a33"/></radialGradient>' +
        '<linearGradient id="ow-gold2" x1="-150" y1="-150" x2="150" y2="150" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#f3e2b8"/><stop offset="1" stop-color="#c8aa6e"/></linearGradient>' +
      '</defs>' +
      '<circle r="222" fill="#070f20"/>' +
      pockets(150, 222, { red: 'url(#ow-red)', black: 'url(#ow-black)', green: 'url(#ow-green)' }) +
      frets(150, 222, 'stroke="#c8aa6e" stroke-width="2.2" fill="none"') +
      '<circle r="221" fill="none" stroke="#e6cf9a" stroke-width="3"/>' +
      '<circle r="150" fill="url(#ow-hub)"/>' +
      '<circle r="150" fill="none" stroke="url(#ow-gold2)" stroke-width="3"/>' +
      '<circle r="128" fill="none" stroke="#c8aa6e" stroke-opacity=".7" stroke-width="1.5"/>' +
      '<circle r="120" fill="none" stroke="#c8aa6e" stroke-opacity=".4" stroke-width="1"/>' +
      `<path d="${[0, 45, 90, 135, 180, 225, 270, 315].map((a) => spoke(64, 120, a)).join('')}" stroke="#c8aa6e" stroke-opacity=".5" stroke-width="1.5" fill="none"/>` +
      `<g fill="#e6cf9a" opacity=".85">${[0, 90, 180, 270].map((a) => `<path d="${diamond(139, a, 12, 12, true)}"/>`).join('')}</g>` +
      '<circle r="64" fill="#0c1a33" stroke="url(#ow-gold2)" stroke-width="2.5"/>' +
      // The score bar's 8 diamond: navy with a gold ring, here with a gold gem inside.
      '<rect x="-30" y="-30" width="60" height="60" rx="8" transform="rotate(45)" fill="#13284a" stroke="#c8aa6e" stroke-width="2.5"/>' +
      '<rect x="-13" y="-13" width="26" height="26" rx="4" transform="rotate(45)" fill="url(#ow-gold2)" filter="drop-shadow(0 0 6px #c8aa6e)"/>';
    return { bowl, rotor, track: 281, pocket: 188, glow: [150, 222] };
  }
}
