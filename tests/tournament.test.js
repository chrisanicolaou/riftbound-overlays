// Unit tests for the tournament overlay's shared logic: state clean-up, score track, game badges, round timer and
// obs-websocket authentication. Run: node --test tests/tournament.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// Runs tournament/shared.js in a sandbox and exposes its top-level functions (as tests/load-widget.js does for widgets).
const sandbox = { TextEncoder, btoa, console, setTimeout, clearTimeout };
const own = new Set(Object.keys(sandbox));
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'tournament', 'shared.js'), 'utf8'), sandbox, { filename: 'tournament/shared.js' });
const t = {};
for (const key of Object.keys(sandbox)) {
  if (!own.has(key) && typeof sandbox[key] === 'function') t[key] = (...args) => structuredClone(sandbox[key](...args));
}

test('normalise fills a missing state with defaults', () => {
  const s = t.normaliseState(undefined);
  assert.equal(s.players.length, 2);
  assert.deepEqual(s.games, [0, 0, 0]);
  assert.equal(s.chat, false);
  assert.equal(s.timer.minutes, 50);
  assert.equal(s.timer.remainingMs, 50 * 60000);
});

test('normalise clamps and rejects bad values', () => {
  const s = t.normaliseState({
    players: [{ name: 'A', points: 12 }, { name: 42, points: -3 }],
    games: [1, 7, 'x'],
    chat: 'yes',
    timer: { minutes: 0, running: true, endsAt: 'soon' }
  });
  assert.equal(s.players[0].points, 8);
  assert.equal(s.players[1].points, 0);
  assert.equal(s.players[1].name, 'Player 2');
  assert.deepEqual(s.games, [1, 0, 0]);
  assert.equal(s.chat, false);
  assert.equal(s.timer.minutes, 1);
  assert.equal(s.timer.running, false);
});

test('card effects are on unless turned off', () => {
  assert.equal(t.normaliseState({}).effects, true);
  assert.equal(t.normaliseState({ effects: false }).effects, false);
  assert.equal(t.normaliseState({ effects: 'no' }).effects, true);
});

test('chat on/off, and older saved states with bottomRight', () => {
  assert.equal(t.normaliseState({ chat: true }).chat, true);
  assert.equal(t.normaliseState({ bottomRight: 'chat' }).chat, true);
  assert.equal(t.normaliseState({ bottomRight: 'card' }).chat, false);
  assert.equal('bottomRight' in t.normaliseState({ bottomRight: 'chat' }), false);
});

test('score segments fill towards the centre', () => {
  const left = t.scoreSegments(3, 'left');
  assert.deepEqual(left.map((s) => s.on), [true, true, true, false, false, false, false]);
  assert.deepEqual(left.map((s) => s.h), [10, 12, 14, 16, 18, 20, 22]);
  const right = t.scoreSegments(3, 'right');
  assert.deepEqual(right.map((s) => s.on), [false, false, false, false, true, true, true]);
  assert.deepEqual(right.map((s) => s.h), [22, 20, 18, 16, 14, 12, 10]);
  assert.ok(t.scoreSegments(8, 'left').every((s) => s.on));
});

test('the 8 diamond lights when either player reaches 8', () => {
  const s = t.normaliseState({});
  assert.equal(t.gameWon(s), false);
  s.players[1].points = 8;
  assert.equal(t.gameWon(s), true);
});

test('game badges: won, lost, current and upcoming', () => {
  assert.deepEqual(t.gameBadges([0, 0, 0], 1), ['current', 'upcoming', 'upcoming']);
  assert.deepEqual(t.gameBadges([1, 0, 0], 1), ['won', 'current', 'upcoming']);
  assert.deepEqual(t.gameBadges([1, 0, 0], 2), ['lost', 'current', 'upcoming']);
  assert.deepEqual(t.gameBadges([1, 2, 0], 2), ['lost', 'won', 'current']);
  // Two wins ends the match: no gold outline on the unplayed game 3.
  assert.deepEqual(t.gameBadges([1, 1, 0], 1), ['won', 'won', 'upcoming']);
  assert.equal(t.currentGame([1, 1, 0]), -1);
  assert.equal(t.currentGame([2, 0, 0]), 1);
  // A correction to game 1 after game 2 was recorded makes game 1 current again.
  assert.equal(t.currentGame([0, 2, 0]), 0);
});

test('clock counts down rounded up, then counts up in overtime', () => {
  assert.equal(t.formatClock(50 * 60000), '50:00');
  assert.equal(t.formatClock(50 * 60000 - 1), '50:00');
  assert.equal(t.formatClock(59001), '01:00');
  assert.equal(t.formatClock(1), '00:01');
  assert.equal(t.formatClock(0), '00:00');
  assert.equal(t.formatClock(-999), '00:00');
  assert.equal(t.formatClock(-1000), '+00:01');
  assert.equal(t.formatClock(-83000), '+01:23');
  assert.equal(t.isOvertime(-999), false);
  assert.equal(t.isOvertime(-1000), true);
});

test('timer start, pause, resume and reset', () => {
  let timer = t.timerReset({ minutes: 50 });
  assert.equal(t.timerRemaining(timer, 0), 3000000);
  timer = t.timerStart(timer, 1000);
  assert.equal(timer.running, true);
  assert.equal(t.timerRemaining(timer, 61000), 3000000 - 60000);
  timer = t.timerPause(timer, 61000);
  assert.equal(timer.running, false);
  assert.equal(t.timerRemaining(timer, 999999), 3000000 - 60000);
  timer = t.timerStart(timer, 100000);
  assert.equal(t.timerRemaining(timer, 100000 + 3000000), -60000); // a minute into overtime
  timer = t.timerReset(timer, 45);
  assert.deepEqual(timer, { minutes: 45, running: false, endsAt: 0, remainingMs: 45 * 60000 });
  assert.deepEqual(t.timerStart(t.timerStart(timer, 5), 99), t.timerStart(timer, 5)); // starting twice changes nothing
});

test('sha256 matches Node crypto', () => {
  for (const text of ['', 'abc', 'x'.repeat(55), 'x'.repeat(56), 'x'.repeat(64), 'Kai\'Sa ✨ 1000 bits '.repeat(20)]) {
    const mine = Buffer.from(t.sha256(new TextEncoder().encode(text))).toString('hex');
    assert.equal(mine, crypto.createHash('sha256').update(text).digest('hex'), `for ${JSON.stringify(text.slice(0, 20))}`);
  }
});

test('obs-websocket auth string', () => {
  const sha = (s) => crypto.createHash('sha256').update(s).digest('base64');
  const expected = sha(sha('hunter2' + 'saltSALT') + 'challenge123');
  assert.equal(t.obsAuth('hunter2', 'saltSALT', 'challenge123'), expected);
});

test('only tagged tournament messages are read', () => {
  assert.equal(t.readMessage({ type: 'state' }), null);
  assert.equal(t.readMessage({ rb: 'other', type: 'state' }), null);
  assert.equal(t.readMessage(null), null);
  assert.equal(t.readMessage({ rb: 'tournament', type: 'hello' }).type, 'hello');
});

test('spotlight: a missing image is blank, but the name stays (for card effects)', () => {
  assert.deepEqual(t.normaliseSpotlight({ name: 'x' }), { image: '', name: 'x', look: '' });
  assert.deepEqual(t.normaliseSpotlight({ image: 42, name: 'x' }), { image: '', name: 'x', look: '' });
  assert.deepEqual(t.normaliseSpotlight(null), { image: '', name: '', look: '' });
  assert.deepEqual(t.normaliseSpotlight({ image: 'cards/a.png', name: 'Seal of Discord' }), { image: 'cards/a.png', name: 'Seal of Discord', look: '' });
});

test('spotlight: the Test button can ask for a look', () => {
  assert.equal(t.normaliseSpotlight({ name: 'Falling Star', look: 'fire' }).look, 'fire');
  assert.equal(t.normaliseSpotlight({ name: 'Falling Star', look: 7 }).look, '');
});

test('detector status: off when silent, stopped or stale', () => {
  assert.equal(t.detectorStatus(null, 0, 1000).s, 'off');
  assert.equal(t.detectorStatus({ mode: 'watching' }, 1000, 1000 + 31000).s, 'off');
  assert.equal(t.detectorStatus({ mode: 'stopped' }, 1000, 2000).s, 'off');
});

test('detector status: watching, quiet, waiting and problems', () => {
  const now = 50000;
  const w = t.detectorStatus({ mode: 'watching', shown: 3, last: 'Pit Rookie', flags: 1 }, now - 5000, now);
  assert.equal(w.s, 'on');
  assert.equal(w.text, 'Watching · 3 cards shown this game, last Pit Rookie · 1 flag in this recording');
  assert.equal(t.detectorStatus({ mode: 'quiet', shown: 1 }, now, now).text, 'Quiet (board still) · 1 card shown this game');
  const waiting = t.detectorStatus({ mode: 'waiting', why: 'OBS is not recording or streaming' }, now, now);
  assert.equal(waiting.s, 'idle');
  assert.equal(waiting.text, 'Waiting: OBS is not recording or streaming');
  assert.equal(t.detectorStatus({ mode: 'no camera' }, now, now).s, 'warn');
  assert.match(t.detectorStatus({ mode: 'watching', sending: false }, now, now).text, /not sending/);
});

// ---- Roulette wheel ----

// A repeatable stand-in for Math.random.
function seeded(seed) {
  let s = seed;
  return () => { s = (s * 16807) % 2147483647; return (s - 1) / 2147483646; };
}

test('wheel: 37 pockets in the European order, 18 red, 18 black, one green 0', () => {
  const order = t.wheelOrder();
  assert.equal(order.length, 37);
  assert.deepEqual([...order].sort((a, b) => a - b), Array.from({ length: 37 }, (_, i) => i));
  assert.equal(order[0], 0);
  assert.equal(t.pocketColour(0), 'green');
  assert.equal(order.filter((n) => t.pocketColour(n) === 'red').length, 18);
  assert.equal(order.filter((n) => t.pocketColour(n) === 'black').length, 18);
  // Colours alternate round the wheel, either side of 0.
  for (let i = 2; i < 37; i++) assert.notEqual(t.pocketColour(order[i]), t.pocketColour(order[i - 1]));
});

test('wheel: the first draw decides red or black, and it never picks 0', () => {
  for (const r of [0, 0.25, 0.4999]) assert.equal(t.pocketColour(t.pickWheelPocket(() => r)), 'red');
  for (const r of [0.5, 0.75, 0.999999]) assert.equal(t.pocketColour(t.pickWheelPocket(() => r)), 'black');
  const rand = seeded(42);
  const counts = { red: 0, black: 0, green: 0 };
  for (let i = 0; i < 20000; i++) counts[t.pocketColour(t.pickWheelPocket(rand))]++;
  assert.equal(counts.green, 0);
  assert.ok(Math.abs(counts.red - 10000) < 300, `red came up ${counts.red} times in 20000`);
});

test('wheel: only pockets 1 to 36 are accepted', () => {
  assert.deepEqual(t.normaliseWheel({ pocket: 17 }), { pocket: 17 });
  for (const pocket of [0, 37, -1, 1.5, '17', null]) assert.equal(t.normaliseWheel({ pocket }), null);
  assert.equal(t.normaliseWheel(null), null);
});

test('wheel: the ball starts on the track and ends in its pocket, without jumps', () => {
  const step = 360 / 37;
  const rand = seeded(7);
  for (let i = 0; i < 200; i++) {
    const pocket = t.pickWheelPocket(rand);
    const plan = t.wheelPlan(pocket, rand);
    assert.ok(plan.settleMs <= 4300, `settles at ${plan.settleMs} ms`);
    assert.equal(t.wheelPose(plan, 0).drop, 0);
    let prev = t.wheelPose(plan, 0);
    for (let ms = 16; ms <= plan.settleMs + 3000; ms += 16) {
      const pose = t.wheelPose(plan, ms);
      assert.ok(Math.abs(pose.ball - prev.ball) < 20, `ball jumps ${pose.ball - prev.ball}° at ${ms} ms`);
      assert.ok(pose.drop >= prev.drop && pose.hop >= 0 && pose.hop <= 1);
      prev = pose;
    }
    // Where the ball rests, measured on the wheel, is inside the chosen pocket.
    const end = t.wheelPose(plan, plan.settleMs + 3000);
    assert.ok(end.settled);
    const onWheel = (((end.ball - end.wheel) % 360) + 360) % 360;
    const off = Math.abs(((onWheel - plan.slot * step + 540) % 360) - 180);
    assert.ok(off < step / 2, `pocket ${pocket}: ${off.toFixed(2)}° from its centre`);
    assert.equal(t.wheelOrder()[plan.slot], pocket);
  }
});
